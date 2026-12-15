from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.routers import health, jobs
from app.api.swagger import configure_swagger
from app.core import config
from app.core.exceptions import AppError

app = FastAPI(title="Solvexa Cloud Web IDE API Gateway (Redis Queue Producer)")

app.add_middleware(
    CORSMiddleware,
    allow_origins=config.ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)


@app.exception_handler(AppError)
def handle_app_error(_request: Request, exc: AppError) -> JSONResponse:
    # HTTPException과 동일한 응답 형태를 유지해 프론트엔드 호환성을 보장한다.
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})


app.include_router(health.router)
app.include_router(jobs.router)
configure_swagger(app)
