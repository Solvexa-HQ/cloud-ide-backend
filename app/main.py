from collections import defaultdict, deque
import base64
import os
import time
from typing import Dict

import docker
import requests
from fastapi import FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

app = FastAPI(title="Solvexa Cloud Web IDE Backend WAS")

# 허용된 프론트엔드 출처(Origin)만 명시적으로 허용 (운영 도메인은 .env의 ALLOWED_ORIGINS로 주입)
ALLOWED_ORIGINS = [
    origin.strip()
    for origin in os.getenv(
        "ALLOWED_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173",
    ).split(",")
    if origin.strip()
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)

# Supabase JWT 검증 설정 (미인증 외부인의 무단 코드 실행 원천 차단)
SUPABASE_URL = os.getenv("SUPABASE_URL", "").rstrip("/")
SUPABASE_ANON_KEY = os.getenv("SUPABASE_ANON_KEY", "")

# 리소스 및 보안 상수 제한
MAX_CODE_BYTES = 32 * 1024       # 입력 소스 코드 최대 크기: 32KB
MAX_STDIN_BYTES = 16 * 1024      # 표준 입력(stdin) 최대 크기: 16KB
MAX_OUTPUT_BYTES = 64 * 1024     # 실행 출력 로그 최대 크기: 64KB (Log Flooding / OOM 방지)
RATE_LIMIT_MAX_REQ = 15          # 사용자당 분당 최대 실행 횟수
RATE_LIMIT_WINDOW_SEC = 60       # Rate Limit 윈도우(초)

# 메모리 기반 사용자별 Rate Limit 버킷
rate_limit_buckets: Dict[str, deque] = defaultdict(deque)

# 호스트 Docker 데몬 연결 (/var/run/docker.sock)
client = docker.from_env()


class CodeRequest(BaseModel):
    language: str = Field(..., min_length=1, max_length=20)
    code: str = Field(..., min_length=1, max_length=32768)
    stdin: str = Field(default="", max_length=16384)


# 지원 언어별 샌드박스 이미지 및 고정 쉘 커맨드 매핑
# 보안: 사용자 코드(CODE_B64)와 표준 입력(STDIN_B64)은 쉘 문자열에 보간하지 않고
#       컨테이너 환경 변수로만 전달하여 OS Command Injection을 원천 차단
LANGUAGE_CONFIG = {
    "python": {
        "image": "python:3.11-alpine",
        "mem_limit": "128m",
        "nano_cpus": 500_000_000,
        "pids_limit": 32,
        "timeout": 5,
        "cmd": [
            "sh",
            "-c",
            'printf "%s" "$CODE_B64" | base64 -d > /workspace/main.py && '
            'printf "%s" "$STDIN_B64" | base64 -d > /workspace/input.txt && '
            "python3 -I /workspace/main.py < /workspace/input.txt",
        ],
    },
    "java": {
        "image": "ide-jvm-sandbox:latest",
        "mem_limit": "256m",
        "nano_cpus": 1_000_000_000,
        "pids_limit": 64,
        "timeout": 10,
        "cmd": [
            "sh",
            "-c",
            'printf "%s" "$CODE_B64" | base64 -d > /workspace/Main.java && '
            'printf "%s" "$STDIN_B64" | base64 -d > /workspace/input.txt && '
            "javac -J-XX:TieredStopAtLevel=1 -J-Xms32m -J-Xmx128m /workspace/Main.java && "
            "java -XX:TieredStopAtLevel=1 -Xms16m -Xmx64m -cp /workspace Main < /workspace/input.txt",
        ],
    },
    "cpp": {
        "image": "frolvlad/alpine-gxx",
        "mem_limit": "128m",
        "nano_cpus": 500_000_000,
        "pids_limit": 32,
        "timeout": 5,
        "cmd": [
            "sh",
            "-c",
            'printf "%s" "$CODE_B64" | base64 -d > /workspace/main.cpp && '
            'printf "%s" "$STDIN_B64" | base64 -d > /workspace/input.txt && '
            "g++ -O2 /workspace/main.cpp -o /workspace/main && /workspace/main < /workspace/input.txt",
        ],
    },
    "kotlin": {
        "image": "ide-jvm-sandbox:latest",
        "mem_limit": "320m",
        "nano_cpus": 1_000_000_000,
        "pids_limit": 64,
        "timeout": 12,
        "cmd": [
            "sh",
            "-c",
            'printf "%s" "$CODE_B64" | base64 -d > /workspace/Main.kt && '
            'printf "%s" "$STDIN_B64" | base64 -d > /workspace/input.txt && '
            "kotlinc -J-XX:TieredStopAtLevel=1 -J-Xms32m -J-Xmx192m /workspace/Main.kt -d /workspace && "
            "kotlin -J-XX:TieredStopAtLevel=1 -J-Xms16m -J-Xmx64m -classpath /workspace MainKt < /workspace/input.txt",
        ],
    },
}


def verify_supabase_token(authorization: str | None) -> str:
    """Authorization Bearer JWT 토큰을 Supabase Auth 서버로 검증하고 user_id를 반환합니다."""
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="인증 토큰이 필요합니다. 로그인 후 다시 시도하세요.")

    token = authorization.split(" ", 1)[1].strip()
    if not token or len(token) > 4096:
        raise HTTPException(status_code=401, detail="유효하지 않은 인증 토큰입니다.")

    if not SUPABASE_URL or not SUPABASE_ANON_KEY:
        raise HTTPException(status_code=503, detail="서버 인증 설정이 구성되지 않았습니다.")

    try:
        resp = requests.get(
            f"{SUPABASE_URL}/auth/v1/user",
            headers={
                "apikey": SUPABASE_ANON_KEY,
                "Authorization": f"Bearer {token}",
            },
            timeout=4,
        )
    except requests.RequestException:
        raise HTTPException(status_code=503, detail="인증 서버 연결에 실패했습니다. 잠시 후 다시 시도하세요.")

    if resp.status_code != 200:
        raise HTTPException(status_code=401, detail="로그인 세션이 만료되었거나 유효하지 않습니다. 다시 로그인하세요.")

    user_data = resp.json()
    user_id = user_data.get("id")
    if not user_id:
        raise HTTPException(status_code=401, detail="사용자 식별 정보를 확인할 수 없습니다.")
    return str(user_id)


def enforce_rate_limit(user_id: str) -> None:
    """사용자별 분당 코드 실행 요청 횟수를 제한하여 DoS 공격을 방어합니다."""
    now = time.monotonic()
    bucket = rate_limit_buckets[user_id]
    while bucket and (now - bucket[0]) > RATE_LIMIT_WINDOW_SEC:
        bucket.popleft()
    if len(bucket) >= RATE_LIMIT_MAX_REQ:
        raise HTTPException(
            status_code=429,
            detail=f"요청이 너무 많습니다. 1분에 최대 {RATE_LIMIT_MAX_REQ}회까지 실행할 수 있습니다.",
        )
    bucket.append(now)


@app.get("/health")
def health_check():
    return {"status": "ok", "message": "WAS is running"}


@app.post("/api/execute")
def execute_code(req: CodeRequest, authorization: str | None = Header(default=None)):
    # 1. Supabase JWT 토큰 검증 (비인가 외부 요청 원천 차단)
    user_id = verify_supabase_token(authorization)

    # 2. 사용자별 Rate Limit 검증 (DoS 방어)
    enforce_rate_limit(user_id)

    # 3. 언어 화이트리스트 및 입력 코드/표준입력 용량·Null 바이트 검증
    lang = req.language.strip().lower()
    if lang not in LANGUAGE_CONFIG:
        raise HTTPException(status_code=400, detail="지원하지 않는 언어입니다.")

    if "\x00" in req.code or "\x00" in req.stdin:
        raise HTTPException(status_code=400, detail="유효하지 않은 제어 문자(Null Byte)가 포함되어 있습니다.")

    code_bytes = req.code.encode("utf-8")
    if len(code_bytes) > MAX_CODE_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"코드 크기가 제한({MAX_CODE_BYTES // 1024}KB)을 초과했습니다.",
        )

    stdin_bytes = req.stdin.encode("utf-8")
    if len(stdin_bytes) > MAX_STDIN_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"표준 입력(stdin) 크기가 제한({MAX_STDIN_BYTES // 1024}KB)을 초과했습니다.",
        )

    config = LANGUAGE_CONFIG[lang]
    b64_code = base64.b64encode(code_bytes).decode("ascii")
    b64_stdin = base64.b64encode(stdin_bytes).decode("ascii")
    timeout_sec = config.get("timeout", 5)

    container = None
    start_time = time.perf_counter()
    try:
        # 4. 최소 권한(Least Privilege) + 읽기 전용 루트 + 비루트(nobody) 격리 컨테이너 실행
        container = client.containers.run(
            image=config["image"],
            command=config["cmd"],
            environment={
                "CODE_B64": b64_code,
                "STDIN_B64": b64_stdin,
                "HOME": "/tmp",
                "TMPDIR": "/tmp",
            },
            working_dir="/workspace",
            user="65534:65534",                         # 비루트(nobody) 실행
            read_only=True,                             # 루트 파일시스템 쓰기 원천 차단
            tmpfs={
                "/workspace": "rw,exec,nosuid,nodev,size=32m,mode=1777",
                "/tmp": "rw,noexec,nosuid,nodev,size=16m,mode=1777",
            },
            cap_drop=["ALL"],                           # 모든 Linux 커널 권한 제거
            security_opt=["no-new-privileges:true"],    # setuid 등 권한 상승 차단
            network_disabled=True,                      # 컨테이너 외부 네트워크 차단
            mem_limit=config.get("mem_limit", "128m"),
            memswap_limit=config.get("mem_limit", "128m"),  # Swap 남용 방지
            nano_cpus=config.get("nano_cpus", 500_000_000),
            pids_limit=config.get("pids_limit", 32),    # 포크 폭탄 방지
            detach=True,
        )

        result = container.wait(timeout=timeout_sec)
        elapsed_ms = int((time.perf_counter() - start_time) * 1000)

        # 5. 출력 로그 크기 상한 제한 (Log Flooding / OOM DoS 방어)
        raw_logs = container.logs(stdout=True, stderr=True)
        if len(raw_logs) > MAX_OUTPUT_BYTES:
            output_text = (
                raw_logs[:MAX_OUTPUT_BYTES].decode("utf-8", errors="replace")
                + f"\n\n... [보안 정책: 출력 크기 제한({MAX_OUTPUT_BYTES // 1024}KB) 초과로 이하 생략됨]"
            )
        else:
            output_text = raw_logs.decode("utf-8", errors="replace")

        return {
            "exit_code": result.get("StatusCode", -1),
            "output": output_text,
            "execution_time_ms": elapsed_ms,
        }

    except HTTPException:
        raise
    except Exception as e:
        elapsed_ms = int((time.perf_counter() - start_time) * 1000)
        if "Read timed out" in str(e) or "timed out" in str(e).lower():
            return {
                "exit_code": 124,
                "output": f"Error: 실행 시간이 초과되었습니다 (Timeout {timeout_sec}s). 무한 루프가 없는지 확인하세요.",
                "execution_time_ms": elapsed_ms,
            }
        raise HTTPException(status_code=500, detail="코드 실행 중 서버 내부 오류가 발생했습니다.")

    finally:
        if container:
            try:
                container.remove(force=True)
            except Exception:
                pass
