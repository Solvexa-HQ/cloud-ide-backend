"""환경 변수 기반 설정과 실행 정책 상수.

API 서버와 Worker가 같은 이미지에서 이 모듈을 공유한다.
Worker 컨테이너에는 .env가 주입되지 않으므로(docker-compose 참고) Supabase/CORS 값은 기본값으로 남지만,
Worker는 해당 값을 사용하지 않는다.
"""
import os

# Redis 브로커
REDIS_HOST = os.getenv("REDIS_HOST", "redis")
REDIS_PORT = int(os.getenv("REDIS_PORT", "6379"))

# 허용된 프론트엔드 출처(Origin) 화이트리스트 (.env의 ALLOWED_ORIGINS로 주입)
ALLOWED_ORIGINS = [
    origin.strip()
    for origin in os.getenv(
        "ALLOWED_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173",
    ).split(",")
    if origin.strip()
]

# Supabase JWT 검증
SUPABASE_URL = os.getenv("SUPABASE_URL", "").rstrip("/")
SUPABASE_ANON_KEY = os.getenv("SUPABASE_ANON_KEY", "")

# 입력 제한
SUPPORTED_LANGUAGES = {"python", "java", "cpp", "kotlin"}
MAX_CODE_BYTES = 32 * 1024       # 입력 소스 코드 최대 32KB
MAX_STDIN_BYTES = 16 * 1024      # 표준 입력(stdin) 최대 16KB

# 큐 백프레셔 / 결과 보관 / Rate Limit
MAX_QUEUE_SIZE = int(os.getenv("MAX_QUEUE_SIZE", "20"))          # 대기열 상한 (초과 시 503 Backpressure)
JOB_TTL_SECONDS = int(os.getenv("JOB_TTL_SECONDS", "300"))       # 작업 결과 Redis 보관 시간 (5분)
RATE_LIMIT_MAX_REQ = int(os.getenv("RATE_LIMIT_MAX_REQ", "15"))  # 사용자당 분당 최대 실행 횟수
RATE_LIMIT_WINDOW_SEC = 60

# /api/execute(동기 호환) 대기 상한. nginx/클라이언트 타임아웃보다 짧아야 한다.
SYNC_EXECUTE_WAIT_SECONDS = 25

# Worker 출력 로그 최대 64KB (OOM / Log Flooding 방지)
MAX_OUTPUT_BYTES = 64 * 1024
