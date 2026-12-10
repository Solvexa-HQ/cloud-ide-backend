import logging
import os
import signal
import sys
import time

import docker
import redis

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [WORKER] %(levelname)s %(message)s",
)
logger = logging.getLogger("sandbox-worker")

REDIS_HOST = os.getenv("REDIS_HOST", "redis")
REDIS_PORT = int(os.getenv("REDIS_PORT", "6379"))
QUEUE_KEY = "ide:exec:queue"
JOB_PREFIX = "ide:job:"
DONE_PREFIX = "ide:job:done:"
JOB_TTL_SECONDS = int(os.getenv("JOB_TTL_SECONDS", "300"))
MAX_OUTPUT_BYTES = 64 * 1024  # 출력 로그 최대 64KB (OOM / Log Flooding 방지)

# 지원 언어별 샌드박스 이미지, 리소스 상한(소형 EC2 최적화) 및 고정 쉘 커맨드
# 보안: 사용자 코드(CODE_B64)와 표준 입력(STDIN_B64)은 컨테이너 환경 변수로만 전달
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
        "mem_limit": "224m",
        "nano_cpus": 1_000_000_000,
        "pids_limit": 64,
        "timeout": 10,
        "cmd": [
            "sh",
            "-c",
            'printf "%s" "$CODE_B64" | base64 -d > /workspace/Main.java && '
            'printf "%s" "$STDIN_B64" | base64 -d > /workspace/input.txt && '
            "javac -J-XX:TieredStopAtLevel=1 -J-Xms32m -J-Xmx112m /workspace/Main.java && "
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
        "mem_limit": "256m",
        "nano_cpus": 1_000_000_000,
        "pids_limit": 64,
        "timeout": 12,
        "cmd": [
            "sh",
            "-c",
            'printf "%s" "$CODE_B64" | base64 -d > /workspace/Main.kt && '
            'printf "%s" "$STDIN_B64" | base64 -d > /workspace/input.txt && '
            "kotlinc -J-XX:TieredStopAtLevel=1 -J-Xms32m -J-Xmx160m /workspace/Main.kt -d /workspace && "
            "kotlin -J-XX:TieredStopAtLevel=1 -J-Xms16m -J-Xmx64m -classpath /workspace MainKt < /workspace/input.txt",
        ],
    },
}

running = True


def _handle_shutdown(signum, _frame):
    global running
    logger.info("Received signal %s, shutting down worker gracefully...", signum)
    running = False


signal.signal(signal.SIGTERM, _handle_shutdown)
signal.signal(signal.SIGINT, _handle_shutdown)


def process_job(r: redis.Redis, docker_client: docker.DockerClient, job_id: str) -> None:
    job_key = f"{JOB_PREFIX}{job_id}"
    done_key = f"{DONE_PREFIX}{job_id}"

    job = r.hgetall(job_key)
    if not job:
        logger.warning("Job %s not found or expired, skipping.", job_id)
        return

    lang = job.get("language", "")
    code_b64 = job.get("code_b64", "")
    stdin_b64 = job.get("stdin_b64", "")
    config = LANGUAGE_CONFIG.get(lang)

    if not config:
        r.hset(
            job_key,
            mapping={
                "status": "failed",
                "exit_code": "400",
                "output": "Error: 지원하지 않는 언어입니다.",
                "execution_time_ms": "0",
            },
        )
        r.rpush(done_key, "1")
        r.expire(done_key, 60)
        return

    # 작업 상태를 running으로 전이
    r.hset(job_key, mapping={"status": "running"})
    timeout_sec = config.get("timeout", 5)

    container = None
    start_time = time.perf_counter()
    try:
        container = docker_client.containers.run(
            image=config["image"],
            command=config["cmd"],
            environment={
                "CODE_B64": code_b64,
                "STDIN_B64": stdin_b64,
                "HOME": "/tmp",
                "TMPDIR": "/tmp",
            },
            working_dir="/workspace",
            user="65534:65534",                         # 비루트(nobody) 실행
            read_only=True,                             # 루트 파일시스템 쓰기 차단
            tmpfs={
                "/workspace": "rw,exec,nosuid,nodev,size=32m,mode=1777",
                "/tmp": "rw,noexec,nosuid,nodev,size=16m,mode=1777",
            },
            cap_drop=["ALL"],                           # Linux 커널 권한 전체 제거
            security_opt=["no-new-privileges:true"],    # 권한 상승 차단
            network_disabled=True,                      # 외부 네트워크 및 AWS IMDS 차단
            mem_limit=config["mem_limit"],
            memswap_limit=config["mem_limit"],
            nano_cpus=config["nano_cpus"],
            pids_limit=config["pids_limit"],
            detach=True,
        )

        result = container.wait(timeout=timeout_sec)
        elapsed_ms = int((time.perf_counter() - start_time) * 1000)

        raw_logs = container.logs(stdout=True, stderr=True)
        if len(raw_logs) > MAX_OUTPUT_BYTES:
            output_text = (
                raw_logs[:MAX_OUTPUT_BYTES].decode("utf-8", errors="replace")
                + f"\n\n... [보안 정책: 출력 크기 제한({MAX_OUTPUT_BYTES // 1024}KB) 초과로 이하 생략됨]"
            )
        else:
            output_text = raw_logs.decode("utf-8", errors="replace")

        exit_code = int(result.get("StatusCode", -1))
        final_status = "completed"
        r.hset(
            job_key,
            mapping={
                "status": final_status,
                "exit_code": str(exit_code),
                "output": output_text,
                "execution_time_ms": str(elapsed_ms),
            },
        )
        logger.info("Job %s finished: lang=%s exit=%s time=%dms", job_id, lang, exit_code, elapsed_ms)

    except Exception as e:
        elapsed_ms = int((time.perf_counter() - start_time) * 1000)
        if "Read timed out" in str(e) or "timed out" in str(e).lower():
            r.hset(
                job_key,
                mapping={
                    "status": "timeout",
                    "exit_code": "124",
                    "output": f"Error: 실행 시간이 초과되었습니다 (Timeout {timeout_sec}s). 무한 루프가 없는지 확인하세요.",
                    "execution_time_ms": str(elapsed_ms),
                },
            )
            logger.warning("Job %s timed out after %ds (lang=%s)", job_id, timeout_sec, lang)
        else:
            logger.exception("Job %s failed with unexpected error", job_id)
            r.hset(
                job_key,
                mapping={
                    "status": "failed",
                    "exit_code": "500",
                    "output": "Error: 샌드박스 워커 실행 중 내부 오류가 발생했습니다.",
                    "execution_time_ms": str(elapsed_ms),
                },
            )
    finally:
        if container:
            try:
                container.remove(force=True)
            except Exception:
                pass
        r.expire(job_key, JOB_TTL_SECONDS)
        r.rpush(done_key, "1")
        r.expire(done_key, 60)


def main() -> None:
    logger.info("Starting Cloud IDE Sandbox Worker (Redis=%s:%s, FIFO sequential execution)...", REDIS_HOST, REDIS_PORT)
    r = redis.Redis(host=REDIS_HOST, port=REDIS_PORT, decode_responses=True, socket_connect_timeout=5)
    docker_client = docker.from_env()

    while running:
        try:
            item = r.blpop(QUEUE_KEY, timeout=3)
            if not item:
                continue
            _, job_id = item
            process_job(r, docker_client, job_id)
        except redis.RedisError as err:
            logger.error("Redis connection error: %s. Retrying in 2s...", err)
            time.sleep(2)
        except Exception:
            logger.exception("Unexpected worker loop error. Continuing...")
            time.sleep(1)

    logger.info("Worker stopped cleanly.")
    sys.exit(0)


if __name__ == "__main__":
    main()
