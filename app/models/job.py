"""API(Producer)와 Worker(Consumer)가 공유하는 Redis 작업 데이터 계약.

키 이름, hash 필드, 상태값을 바꾸면 실행 중인 API/Worker 사이 및 이미 적재된 작업과의 정합성이 깨지므로
두 프로세스를 함께 배포해야 한다.
"""
from enum import StrEnum

QUEUE_KEY = "ide:exec:queue"
JOB_PREFIX = "ide:job:"
DONE_PREFIX = "ide:job:done:"

# 완료 신호 리스트는 /api/execute의 BLPOP이 소비하며, 소비되지 않은 신호만 이 시간 후 정리된다.
DONE_SIGNAL_TTL_SECONDS = 60


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    TIMEOUT = "timeout"
    FAILED = "failed"


class JobField(StrEnum):
    """작업 hash(ide:job:{job_id})의 필드명. Redis 특성상 모든 값은 문자열로 저장된다."""

    JOB_ID = "job_id"
    OWNER_ID = "owner_id"
    LANGUAGE = "language"
    CODE_B64 = "code_b64"
    STDIN_B64 = "stdin_b64"
    STATUS = "status"
    EXIT_CODE = "exit_code"
    OUTPUT = "output"
    EXECUTION_TIME_MS = "execution_time_ms"
    CREATED_AT = "created_at"


def job_key(job_id: str) -> str:
    return f"{JOB_PREFIX}{job_id}"


def done_key(job_id: str) -> str:
    return f"{DONE_PREFIX}{job_id}"
