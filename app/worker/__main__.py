"""샌드박스 Worker 진입점: `python -m app.worker`

Redis 큐에서 작업을 하나씩 꺼내 순차 실행한다. 동시에 실행되는 샌드박스 컨테이너를 1개로 제한해
소형 EC2의 메모리 한도를 지키기 위한 구조이므로, 병렬 처리로 바꿀 때는 리소스 상한을 함께 검토해야 한다.
"""
import logging
import signal
import sys
import threading
import time

import docker
import redis

from app.core import config
from app.core.redis import create_redis_client
from app.repositories.job_repository import JobRepository
from app.worker.processor import process_job

logger = logging.getLogger("sandbox-worker")

# BLPOP 대기 시간. 종료 신호를 받은 뒤 최대 이 시간 안에 루프가 멈춘다.
POLL_TIMEOUT_SECONDS = 3


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [WORKER] %(levelname)s %(message)s",
    )

    shutdown = threading.Event()

    def _handle_shutdown(signum, _frame):
        logger.info("Received signal %s, shutting down worker gracefully...", signum)
        shutdown.set()

    signal.signal(signal.SIGTERM, _handle_shutdown)
    signal.signal(signal.SIGINT, _handle_shutdown)

    logger.info(
        "Starting Cloud IDE Sandbox Worker (Redis=%s:%s, FIFO sequential execution)...",
        config.REDIS_HOST,
        config.REDIS_PORT,
    )
    repo = JobRepository(create_redis_client(socket_connect_timeout=5))
    docker_client = docker.from_env()

    while not shutdown.is_set():
        try:
            job_id = repo.pop_next(timeout=POLL_TIMEOUT_SECONDS)
            if job_id is None:
                continue
            process_job(repo, docker_client, job_id)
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
