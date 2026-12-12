from pydantic import BaseModel, Field


class CodeRequest(BaseModel):
    # max_length는 문자 수 기준의 1차 방어선이며, 바이트 기준 제한은 job_service에서 다시 검사한다.
    language: str = Field(..., min_length=1, max_length=20)
    code: str = Field(..., min_length=1, max_length=32768)
    stdin: str = Field(default="", max_length=16384)
