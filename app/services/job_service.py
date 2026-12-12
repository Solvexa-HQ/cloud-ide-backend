import base64
import time
import uuid
from typing import Any

import redis

from app.core import config
from app.core.exceptions import AppError
from app.models.job import JobField, JobStatus
from app.repositories.job_repository import JobRepository
from app.schemas.job import CodeRequest
from app.services.rate_limiter import RateLimiter


def _validate(req: CodeRequest) -> tuple[str, bytes, bytes]:
    """사용자 입력을 검증하고 (정규화된 언어, 코드 바이트, stdin 바이트)를 반환한다."""
    lang = req.language.strip().lower()
    if lang not in config.SUPPORTED_LANGUAGES:
        raise AppError(400, "지원하지 않는 언어입니다.")

    if "\x00" in req.code or "\x00" in req.stdin:
        raise AppError(400, "유효하지 않은 제어 문자(Null Byte)가 포함되어 있습니다.")

    code_bytes = req.code.encode("utf-8")
    if len(code_bytes) > config.MAX_CODE_BYTES:
        raise AppError(413, f"코드 크기가 제한({config.MAX_CODE_BYTES // 1024}KB)을 초과했습니다.")

    stdin_bytes = req.stdin.encode("utf-8")
    if len(stdin_bytes) > config.MAX_STDIN_BYTES:
        raise AppError(
            413, f"표준 입력(stdin) 크기가 제한({config.MAX_STDIN_BYTES // 1024}KB)을 초과했습니다."
        )

    return lang, code_bytes, stdin_bytes


def _to_int(raw: str, default: int | None) -> int | None:
    return int(raw) if raw != "" else default


class JobService:
    def __init__(self, repository: JobRepository, rate_limiter: RateLimiter) -> None:
        self._repo = repository
        self._rate_limiter = rate_limiter

    def submit(self, req: CodeRequest, user_id: str) -> tuple[str, int]:
        """Rate Limit 확인 후 입력을 검증하고 큐에 적재한다. (job_id, 대기 순번)을 반환한다."""
        self._rate_limiter.enforce(user_id)
        lang, code_bytes, stdin_bytes = _validate(req)

        try:
            # 길이 확인과 적재 사이에 경합이 있어 상한을 약간 넘을 수 있다(기존 동작 유지).
            if self._repo.queue_length() >= config.MAX_QUEUE_SIZE:
                raise AppError(
                    503,
                    f"현재 실행 대기열이 가득 찼습니다 (최대 {config.MAX_QUEUE_SIZE}건). 잠시 후 다시 시도하세요.",
                )

            job_id = uuid.uuid4().hex
            fields = {
                JobField.JOB_ID: job_id,
                JobField.OWNER_ID: user_id,
                JobField.LANGUAGE: lang,
                JobField.CODE_B64: base64.b64encode(code_bytes).decode("ascii"),
                JobField.STDIN_B64: base64.b64encode(stdin_bytes).decode("ascii"),
                JobField.STATUS: JobStatus.QUEUED,
                JobField.EXIT_CODE: "",
                JobField.OUTPUT: "",
                JobField.EXECUTION_TIME_MS: "",
                JobField.CREATED_AT: str(int(time.time())),
            }
            queue_position = self._repo.enqueue(job_id, fields)
            return job_id, queue_position
        except redis.RedisError:
            raise AppError(503, "작업 대기열(Redis)에 작업을 등록하지 못했습니다.")

    def get_status(self, job_id: str, user_id: str) -> dict[str, Any]:
        if not job_id.isalnum() or len(job_id) > 64:
            raise AppError(400, "유효하지 않은 작업 ID입니다.")

        try:
            job = self._repo.get(job_id)
        except redis.RedisError:
            raise AppError(503, "작업 상태 조회 중 Redis 오류가 발생했습니다.")

        if not job:
            raise AppError(404, "작업을 찾을 수 없거나 보관 기간(5분)이 만료되었습니다.")

        if job.get(JobField.OWNER_ID) != user_id:
            raise AppError(403, "본인이 요청한 작업만 조회할 수 있습니다.")

        status = job.get(JobField.STATUS, JobStatus.QUEUED)
        queue_position = 0
        if status == JobStatus.QUEUED:
            try:
                queued_ids = self._repo.queued_job_ids(config.MAX_QUEUE_SIZE)
                if job_id in queued_ids:
                    queue_position = queued_ids.index(job_id) + 1
            except redis.RedisError:
                queue_position = 0

        return {
            "job_id": job_id,
            "status": status,
            "queue_position": queue_position,
            "exit_code": _to_int(job.get(JobField.EXIT_CODE, ""), None),
            "output": job.get(JobField.OUTPUT, ""),
            "execution_time_ms": _to_int(job.get(JobField.EXECUTION_TIME_MS, ""), None),
        }

    def execute_and_wait(self, req: CodeRequest, user_id: str) -> dict[str, Any]:
        """기존 동기 호출(/api/execute) 호환: 큐에 적재한 뒤 Worker의 완료 신호를 기다린다."""
        job_id, _ = self.submit(req, user_id)

        try:
            signaled = self._repo.wait_done(job_id, timeout=config.SYNC_EXECUTE_WAIT_SECONDS)
        except redis.RedisError:
            raise AppError(503, "작업 대기열 통신 중 오류가 발생했습니다.")

        if not signaled:
            return {
                "exit_code": 124,
                "output": "Error: 대기열 처리 시간이 초과되었습니다. 잠시 후 다시 시도하세요.",
                "execution_time_ms": config.SYNC_EXECUTE_WAIT_SECONDS * 1000,
            }

        # TODO: 기존 동작 유지 — 여기서 Redis 오류가 나면 503이 아닌 500으로 응답된다(별도 개선 대상).
        job = self._repo.get(job_id)
        return {
            "exit_code": _to_int(job.get(JobField.EXIT_CODE, "-1"), -1),
            "output": job.get(JobField.OUTPUT, ""),
            "execution_time_ms": _to_int(job.get(JobField.EXECUTION_TIME_MS, "0"), 0),
        }
