import logging

import docker

from app.models.job import JobField, JobStatus
from app.repositories.job_repository import JobRepository
from app.worker.languages import LANGUAGE_CONFIG
from app.worker.sandbox import (
    SandboxExecutionError,
    SandboxTimeoutError,
    run_in_sandbox,
)

logger = logging.getLogger("sandbox-worker")


def process_job(repo: JobRepository, docker_client: docker.DockerClient, job_id: str) -> None:
    """큐에서 꺼낸 작업 하나를 실행하고 결과와 완료 신호를 Redis에 기록한다.

    상태 전이: queued → running → completed | timeout | failed
    Redis 오류는 여기서 처리하지 않고 Worker 루프로 올려 재시도 대기하게 한다.
    """
    job = repo.get(job_id)
    if not job:
        logger.warning("Job %s not found or expired, skipping.", job_id)
        return

    lang = job.get(JobField.LANGUAGE, "")
    lang_config = LANGUAGE_CONFIG.get(lang)

    if not lang_config:
        repo.update(
            job_id,
            {
                JobField.STATUS: JobStatus.FAILED,
                JobField.EXIT_CODE: "400",
                JobField.OUTPUT: "Error: 지원하지 않는 언어입니다.",
                JobField.EXECUTION_TIME_MS: "0",
            },
        )
        repo.signal_done(job_id)
        return

    repo.update(job_id, {JobField.STATUS: JobStatus.RUNNING})
    timeout_sec = lang_config.get("timeout", 5)

    try:
        result = run_in_sandbox(
            docker_client,
            lang_config,
            code_b64=job.get(JobField.CODE_B64, ""),
            stdin_b64=job.get(JobField.STDIN_B64, ""),
        )
        repo.update(
            job_id,
            {
                JobField.STATUS: JobStatus.COMPLETED,
                JobField.EXIT_CODE: str(result.exit_code),
                JobField.OUTPUT: result.output,
                JobField.EXECUTION_TIME_MS: str(result.elapsed_ms),
            },
        )
        logger.info(
            "Job %s finished: lang=%s exit=%s time=%dms", job_id, lang, result.exit_code, result.elapsed_ms
        )
    except SandboxTimeoutError as e:
        repo.update(
            job_id,
            {
                JobField.STATUS: JobStatus.TIMEOUT,
                JobField.EXIT_CODE: "124",
                JobField.OUTPUT: f"Error: 실행 시간이 초과되었습니다 (Timeout {timeout_sec}s). 무한 루프가 없는지 확인하세요.",
                JobField.EXECUTION_TIME_MS: str(e.elapsed_ms),
            },
        )
        logger.warning("Job %s timed out after %ds (lang=%s)", job_id, timeout_sec, lang)
    except SandboxExecutionError as e:
        logger.exception("Job %s failed with unexpected error", job_id)
        repo.update(
            job_id,
            {
                JobField.STATUS: JobStatus.FAILED,
                JobField.EXIT_CODE: "500",
                JobField.OUTPUT: "Error: 샌드박스 워커 실행 중 내부 오류가 발생했습니다.",
                JobField.EXECUTION_TIME_MS: str(e.elapsed_ms),
            },
        )
    finally:
        # 결과 보관 시간은 완료 시점부터 다시 계산하고, /api/execute 대기자를 항상 깨운다.
        repo.refresh_ttl(job_id)
        repo.signal_done(job_id)
