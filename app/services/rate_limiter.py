import redis

from app.core import config
from app.core.exceptions import AppError

RATE_PREFIX = "ide:rate:"


class RateLimiter:
    """Redis 카운터(INCR + EXPIRE) 기반 사용자별 고정 윈도우 Rate Limit.

    API 서버가 여러 개로 늘어나도 Redis를 공유하므로 제한이 일관되게 적용된다.
    """

    def __init__(self, client: redis.Redis) -> None:
        self._r = client

    def enforce(self, user_id: str) -> None:
        key = f"{RATE_PREFIX}{user_id}"
        try:
            count = self._r.incr(key)
            if count == 1:
                self._r.expire(key, config.RATE_LIMIT_WINDOW_SEC)
        except redis.RedisError:
            raise AppError(503, "작업 대기열(Redis) 연결이 일시적으로 불안정합니다.")

        if count > config.RATE_LIMIT_MAX_REQ:
            raise AppError(
                429,
                f"요청이 너무 많습니다. 1분에 최대 {config.RATE_LIMIT_MAX_REQ}회까지 실행할 수 있습니다.",
            )
