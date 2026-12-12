from typing import Optional

import requests

from app.core import config
from app.core.exceptions import AppError


def verify_supabase_token(authorization: Optional[str]) -> str:
    """Authorization Bearer JWT 토큰을 Supabase Auth 서버로 검증하고 user_id를 반환합니다."""
    if not authorization or not authorization.startswith("Bearer "):
        raise AppError(401, "인증 토큰이 필요합니다. 로그인 후 다시 시도하세요.")

    token = authorization.split(" ", 1)[1].strip()
    if not token or len(token) > 4096:
        raise AppError(401, "유효하지 않은 인증 토큰입니다.")

    if not config.SUPABASE_URL or not config.SUPABASE_ANON_KEY:
        raise AppError(503, "서버 인증 설정이 구성되지 않았습니다.")

    try:
        resp = requests.get(
            f"{config.SUPABASE_URL}/auth/v1/user",
            headers={
                "apikey": config.SUPABASE_ANON_KEY,
                "Authorization": f"Bearer {token}",
            },
            timeout=4,
        )
    except requests.RequestException:
        raise AppError(503, "인증 서버 연결에 실패했습니다. 잠시 후 다시 시도하세요.")

    if resp.status_code != 200:
        raise AppError(401, "로그인 세션이 만료되었거나 유효하지 않습니다. 다시 로그인하세요.")

    user_id = resp.json().get("id")
    if not user_id:
        raise AppError(401, "사용자 식별 정보를 확인할 수 없습니다.")
    return str(user_id)
