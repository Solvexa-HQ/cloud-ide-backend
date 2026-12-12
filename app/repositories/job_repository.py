import redis

from app.core import config
from app.models.job import (
    DONE_SIGNAL_TTL_SECONDS,
    QUEUE_KEY,
    done_key,
    job_key,
)


class JobRepository:
    """작업 큐(list)와 작업 상태(hash)에 대한 Redis 접근을 담당한다.

    redis.RedisError는 변환하지 않고 그대로 올린다. 오류를 어떤 응답/재시도로 다룰지는
    호출하는 쪽(API 서비스, Worker 루프)의 책임이다.
    """

    def __init__(self, client: redis.Redis) -> None:
        self._r = client

    # --- 공통 ---
    def ping(self) -> bool:
        return bool(self._r.ping())

    def queue_length(self) -> int:
        return int(self._r.llen(QUEUE_KEY))

    def get(self, job_id: str) -> dict[str, str]:
        return self._r.hgetall(job_key(job_id))

    # --- API(Producer) ---
    def enqueue(self, job_id: str, fields: dict[str, str]) -> int:
        """작업 hash 저장, TTL 설정, 큐 적재를 하나의 트랜잭션으로 처리하고 대기 순번을 반환한다."""
        key = job_key(job_id)
        pipe = self._r.pipeline()
        pipe.hset(key, mapping=fields)
        pipe.expire(key, config.JOB_TTL_SECONDS)
        pipe.rpush(QUEUE_KEY, job_id)
        results = pipe.execute()
        return int(results[-1])

    def queued_job_ids(self, limit: int) -> list[str]:
        return self._r.lrange(QUEUE_KEY, 0, limit)

    def wait_done(self, job_id: str, timeout: int) -> bool:
        return self._r.blpop(done_key(job_id), timeout=timeout) is not None

    # --- Worker(Consumer) ---
    def pop_next(self, timeout: int) -> str | None:
        item = self._r.blpop(QUEUE_KEY, timeout=timeout)
        if not item:
            return None
        _, job_id = item
        return job_id

    def update(self, job_id: str, fields: dict[str, str]) -> None:
        self._r.hset(job_key(job_id), mapping=fields)

    def refresh_ttl(self, job_id: str) -> None:
        self._r.expire(job_key(job_id), config.JOB_TTL_SECONDS)

    def signal_done(self, job_id: str) -> None:
        """/api/execute에서 BLPOP으로 대기 중인 요청을 깨운다."""
        key = done_key(job_id)
        self._r.rpush(key, "1")
        self._r.expire(key, DONE_SIGNAL_TTL_SECONDS)
