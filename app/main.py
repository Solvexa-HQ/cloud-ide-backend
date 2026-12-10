import base64
import json
import os
import time
import uuid
from typing import Optional

import redis
import requests
from fastapi import FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

app = FastAPI(title="Solvexa Cloud Web IDE API Gateway (Redis Queue Producer)")

# 허용된 프론트엔드 출처(Origin) 화이트리스트 (.env의 ALLOWED_ORIGINS로 주입)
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

# Supabase JWT 검증 설정
SUPABASE_URL = os.getenv("SUPABASE_URL", "").rstrip("/")
SUPABASE_ANON_KEY = os.getenv("SUPABASE_ANON_KEY", "")

# Redis 브로커 연결 설정 (API 서버는 Docker 소켓 권한 없이 Redis 큐에만 작업 적재)
REDIS_HOST = os.getenv("REDIS_HOST", "redis")
REDIS_PORT = int(os.getenv("REDIS_PORT", "6379"))
QUEUE_KEY = "ide:exec:queue"
JOB_PREFIX = "ide:job:"
DONE_PREFIX = "ide:job:done:"
RATE_PREFIX = "ide:rate:"

SUPPORTED_LANGUAGES = {"python", "java", "cpp", "kotlin"}
MAX_CODE_BYTES = 32 * 1024       # 입력 소스 코드 최대 32KB
MAX_STDIN_BYTES = 16 * 1024      # 표준 입력(stdin) 최대 16KB
MAX_QUEUE_SIZE = int(os.getenv("MAX_QUEUE_SIZE", "20"))          # 대기열 상한 (초과 시 503 Backpressure)
JOB_TTL_SECONDS = int(os.getenv("JOB_TTL_SECONDS", "300"))       # 작업 결과 Redis 보관 시간 (5분)
RATE_LIMIT_MAX_REQ = int(os.getenv("RATE_LIMIT_MAX_REQ", "15"))  # 사용자당 분당 최대 실행 횟수
RATE_LIMIT_WINDOW_SEC = 60

redis_client = redis.Redis(
    host=REDIS_HOST,
    port=REDIS_PORT,
    decode_responses=True,
    socket_connect_timeout=3,
    socket_timeout=30,
)


class CodeRequest(BaseModel):
    language: str = Field(..., min_length=1, max_length=20)
    code: str = Field(..., min_length=1, max_length=32768)
    stdin: str = Field(default="", max_length=16384)


def verify_supabase_token(authorization: Optional[str]) -> str:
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

    user_id = resp.json().get("id")
    if not user_id:
        raise HTTPException(status_code=401, detail="사용자 식별 정보를 확인할 수 없습니다.")
    return str(user_id)


def enforce_distributed_rate_limit(user_id: str) -> None:
    """Redis 원자적 카운터(INCR + EXPIRE) 기반 사용자별 분당 요청 횟수 제한"""
    key = f"{RATE_PREFIX}{user_id}"
    try:
        count = redis_client.incr(key)
        if count == 1:
            redis_client.expire(key, RATE_LIMIT_WINDOW_SEC)
    except redis.RedisError:
        raise HTTPException(status_code=503, detail="작업 대기열(Redis) 연결이 일시적으로 불안정합니다.")

    if count > RATE_LIMIT_MAX_REQ:
        raise HTTPException(
            status_code=429,
            detail=f"요청이 너무 많습니다. 1분에 최대 {RATE_LIMIT_MAX_REQ}회까지 실행할 수 있습니다.",
        )


def validate_and_enqueue(req: CodeRequest, user_id: str) -> tuple[str, int]:
    """입력 검증 및 Redis FIFO 큐 적재 (대기열 포화 시 503 Backpressure 반환)"""
    lang = req.language.strip().lower()
    if lang not in SUPPORTED_LANGUAGES:
        raise HTTPException(status_code=400, detail="지원하지 않는 언어입니다.")

    if "\x00" in req.code or "\x00" in req.stdin:
        raise HTTPException(status_code=400, detail="유효하지 않은 제어 문자(Null Byte)가 포함되어 있습니다.")

    code_bytes = req.code.encode("utf-8")
    if len(code_bytes) > MAX_CODE_BYTES:
        raise HTTPException(status_code=413, detail=f"코드 크기가 제한({MAX_CODE_BYTES // 1024}KB)을 초과했습니다.")

    stdin_bytes = req.stdin.encode("utf-8")
    if len(stdin_bytes) > MAX_STDIN_BYTES:
        raise HTTPException(status_code=413, detail=f"표준 입력(stdin) 크기가 제한({MAX_STDIN_BYTES // 1024}KB)을 초과했습니다.")

    try:
        current_len = redis_client.llen(QUEUE_KEY)
        if current_len >= MAX_QUEUE_SIZE:
            raise HTTPException(
                status_code=503,
                detail=f"현재 실행 대기열이 가득 찼습니다 (최대 {MAX_QUEUE_SIZE}건). 잠시 후 다시 시도하세요.",
            )

        job_id = uuid.uuid4().hex
        job_key = f"{JOB_PREFIX}{job_id}"
        payload = {
            "job_id": job_id,
            "owner_id": user_id,
            "language": lang,
            "code_b64": base64.b64encode(code_bytes).decode("ascii"),
            "stdin_b64": base64.b64encode(stdin_bytes).decode("ascii"),
            "status": "queued",
            "exit_code": "",
            "output": "",
            "execution_time_ms": "",
            "created_at": str(int(time.time())),
        }

        pipe = redis_client.pipeline()
        pipe.hset(job_key, mapping=payload)
        pipe.expire(job_key, JOB_TTL_SECONDS)
        pipe.rpush(QUEUE_KEY, job_id)
        results = pipe.execute()
        queue_position = int(results[-1])
        return job_id, queue_position
    except HTTPException:
        raise
    except redis.RedisError:
        raise HTTPException(status_code=503, detail="작업 대기열(Redis)에 작업을 등록하지 못했습니다.")


@app.get("/health")
def health_check():
    """WAS 및 Redis 큐 상태 점검"""
    try:
        redis_ok = bool(redis_client.ping())
        queue_depth = int(redis_client.llen(QUEUE_KEY))
    except redis.RedisError:
        redis_ok = False
        queue_depth = -1
    return {
        "status": "ok" if redis_ok else "degraded",
        "message": "WAS is running",
        "redis": "connected" if redis_ok else "disconnected",
        "queue_depth": queue_depth,
    }


@app.post("/api/jobs", status_code=202)
def submit_job(req: CodeRequest, authorization: Optional[str] = Header(default=None)):
    """비동기 코드 실행 작업 제출 (Redis FIFO 큐에 등록하고 즉시 job_id 및 대기 순번 반환)"""
    user_id = verify_supabase_token(authorization)
    enforce_distributed_rate_limit(user_id)
    job_id, queue_position = validate_and_enqueue(req, user_id)
    return {
        "job_id": job_id,
        "status": "queued",
        "queue_position": queue_position,
    }


@app.get("/api/jobs/{job_id}")
def get_job_status(job_id: str, authorization: Optional[str] = Header(default=None)):
    """제출한 작업의 현재 상태(queued/running/completed/timeout/failed), 대기 순번 및 결과 조회"""
    user_id = verify_supabase_token(authorization)
    if not job_id.isalnum() or len(job_id) > 64:
        raise HTTPException(status_code=400, detail="유효하지 않은 작업 ID입니다.")

    job_key = f"{JOB_PREFIX}{job_id}"
    try:
        job = redis_client.hgetall(job_key)
    except redis.RedisError:
        raise HTTPException(status_code=503, detail="작업 상태 조회 중 Redis 오류가 발생했습니다.")

    if not job:
        raise HTTPException(status_code=404, detail="작업을 찾을 수 없거나 보관 기간(5분)이 만료되었습니다.")

    if job.get("owner_id") != user_id:
        raise HTTPException(status_code=403, detail="본인이 요청한 작업만 조회할 수 있습니다.")

    status = job.get("status", "queued")
    queue_position = 0
    if status == "queued":
        try:
            queued_ids = redis_client.lrange(QUEUE_KEY, 0, MAX_QUEUE_SIZE)
            if job_id in queued_ids:
                queue_position = queued_ids.index(job_id) + 1
        except redis.RedisError:
            queue_position = 0

    exit_code_raw = job.get("exit_code", "")
    time_ms_raw = job.get("execution_time_ms", "")

    return {
        "job_id": job_id,
        "status": status,
        "queue_position": queue_position,
        "exit_code": int(exit_code_raw) if exit_code_raw != "" else None,
        "output": job.get("output", ""),
        "execution_time_ms": int(time_ms_raw) if time_ms_raw != "" else None,
    }


@app.post("/api/execute")
def execute_code_sync_compat(req: CodeRequest, authorization: Optional[str] = Header(default=None)):
    """기존 동기 호출(/api/execute) 하위 호환 엔드포인트 — 내부적으로 Redis 큐를 거쳐 실행"""
    user_id = verify_supabase_token(authorization)
    enforce_distributed_rate_limit(user_id)
    job_id, _ = validate_and_enqueue(req, user_id)

    done_key = f"{DONE_PREFIX}{job_id}"
    try:
        signaled = redis_client.blpop(done_key, timeout=25)
    except redis.RedisError:
        raise HTTPException(status_code=503, detail="작업 대기열 통신 중 오류가 발생했습니다.")

    if not signaled:
        return {
            "exit_code": 124,
            "output": "Error: 대기열 처리 시간이 초과되었습니다. 잠시 후 다시 시도하세요.",
            "execution_time_ms": 25000,
        }

    job = redis_client.hgetall(f"{JOB_PREFIX}{job_id}")
    exit_code_raw = job.get("exit_code", "-1")
    time_ms_raw = job.get("execution_time_ms", "0")
    return {
        "exit_code": int(exit_code_raw) if exit_code_raw != "" else -1,
        "output": job.get("output", ""),
        "execution_time_ms": int(time_ms_raw) if time_ms_raw != "" else 0,
    }
