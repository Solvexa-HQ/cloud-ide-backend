import redis
from fastapi import APIRouter, Depends

from app.api.deps import get_job_repository
from app.repositories.job_repository import JobRepository

router = APIRouter()


@router.get("/health")
def health_check(repo: JobRepository = Depends(get_job_repository)):
    """WAS 및 Redis 큐 상태 점검"""
    try:
        redis_ok = repo.ping()
        queue_depth = repo.queue_length()
    except redis.RedisError:
        redis_ok = False
        queue_depth = -1
    return {
        "status": "ok" if redis_ok else "degraded",
        "message": "WAS is running",
        "redis": "connected" if redis_ok else "disconnected",
        "queue_depth": queue_depth,
    }
