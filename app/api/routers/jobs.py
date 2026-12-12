from fastapi import APIRouter, Depends

from app.api.deps import get_current_user, get_job_service
from app.models.job import JobStatus
from app.schemas.job import CodeRequest
from app.services.job_service import JobService

# 엔드포인트는 async가 아닌 def로 둔다. redis/requests가 동기 라이브러리이므로
# async def에서 호출하면 /api/execute의 BLPOP(최대 25초)이 이벤트 루프 전체를 막는다.
# def 엔드포인트는 FastAPI가 스레드풀에서 실행한다.
router = APIRouter(prefix="/api")


@router.post("/jobs", status_code=202)
def submit_job(
    req: CodeRequest,
    user_id: str = Depends(get_current_user),
    job_service: JobService = Depends(get_job_service),
):
    """비동기 코드 실행 작업 제출 (Redis FIFO 큐에 등록하고 즉시 job_id 및 대기 순번 반환)"""
    job_id, queue_position = job_service.submit(req, user_id)
    return {
        "job_id": job_id,
        "status": JobStatus.QUEUED,
        "queue_position": queue_position,
    }


@router.get("/jobs/{job_id}")
def get_job_status(
    job_id: str,
    user_id: str = Depends(get_current_user),
    job_service: JobService = Depends(get_job_service),
):
    """제출한 작업의 현재 상태(queued/running/completed/timeout/failed), 대기 순번 및 결과 조회"""
    return job_service.get_status(job_id, user_id)


@router.post("/execute")
def execute_code_sync_compat(
    req: CodeRequest,
    user_id: str = Depends(get_current_user),
    job_service: JobService = Depends(get_job_service),
):
    """기존 동기 호출(/api/execute) 하위 호환 엔드포인트 — 내부적으로 Redis 큐를 거쳐 실행"""
    return job_service.execute_and_wait(req, user_id)
