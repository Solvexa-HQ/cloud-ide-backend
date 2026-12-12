from typing import Optional

import redis
from fastapi import Depends, Header

from app.core.redis import create_redis_client
from app.repositories.job_repository import JobRepository
from app.services import auth_service
from app.services.job_service import JobService
from app.services.rate_limiter import RateLimiter

# 프로세스당 하나의 커넥션 풀을 공유한다. socket_timeout(30초)은 /api/execute의 BLPOP(25초)보다 길어야 한다.
_redis_client = create_redis_client(socket_connect_timeout=3, socket_timeout=30)


def get_redis() -> redis.Redis:
    return _redis_client


def get_job_repository(client: redis.Redis = Depends(get_redis)) -> JobRepository:
    return JobRepository(client)


def get_job_service(client: redis.Redis = Depends(get_redis)) -> JobService:
    return JobService(JobRepository(client), RateLimiter(client))


def get_current_user(authorization: Optional[str] = Header(default=None)) -> str:
    """Supabase로 토큰을 검증하고 user_id를 반환한다."""
    return auth_service.verify_supabase_token(authorization)
