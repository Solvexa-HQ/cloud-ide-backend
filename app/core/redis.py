import redis

from app.core import config


def create_redis_client(
    socket_connect_timeout: float,
    socket_timeout: float | None = None,
) -> redis.Redis:
    """Redis 클라이언트를 생성한다. 실제 연결은 첫 명령 실행 시점에 맺어진다.

    API는 /api/execute의 BLPOP(25초)보다 긴 socket_timeout이 필요하고,
    Worker는 BLPOP 대기 중 끊기지 않도록 socket_timeout을 두지 않는다.
    """
    return redis.Redis(
        host=config.REDIS_HOST,
        port=config.REDIS_PORT,
        decode_responses=True,
        socket_connect_timeout=socket_connect_timeout,
        socket_timeout=socket_timeout,
    )
