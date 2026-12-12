class AppError(Exception):
    """클라이언트에게 그대로 전달할 오류.

    서비스 계층이 FastAPI(HTTPException)에 의존하지 않도록 두는 예외이며,
    app.main의 핸들러가 HTTPException과 동일한 {"detail": ...} 형태로 변환한다.
    """

    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail
