# Solvexa-HQ | Cloud IDE Backend & Sandbox (`cloud-ide-backend`)

> **[Solvexa-HQ 메인 프로젝트 허브 (`solvexa-platform`)](https://github.com/Solvexa-HQ/solvexa-platform) — Phase 2: Backend Execution Engine & Infrastructure (`v2.0`)**  
> **Redis FIFO 작업 대기열 + 독립 비동기 Sandbox Worker** 아키텍처를 기반으로, [Phase 1: Cloud Web IDE (`cloud-web-ide`)](https://github.com/Solvexa-HQ/cloud-web-ide)의 코드 실행 요청을 대량 트래픽 상황에서도 안전하게 순차 처리하는 AWS EC2 백엔드 서버 및 멀티 프로젝트 인프라 관리 레포지토리입니다.

---

## 1. 프로젝트 개요 및 아키텍처 (`v2.0`)

```mermaid
flowchart LR
    FE["Phase 1: Cloud Web IDE\n(CloudFront / S3 Frontend)"]
    SB["Supabase Auth\n(/auth/v1/user JWT 검증)"]

    subgraph EC2["AWS EC2 (Docker Compose · 상주 4종 실측 RAM ~91MB)"]
        NGINX["Nginx Reverse Proxy\n(443 SSL · mem 48m)"]
        WAS["FastAPI API Gateway\n(Producer · mem 128m\nDocker 소켓 미마운트)"]
        REDIS["Redis 7 Alpine Queue\n(FIFO + Rate Limit · mem 48m)"]
        WORKER["Sandbox Worker\n(Consumer · mem 96m\n동시 컨테이너 1개 보장)"]

        subgraph SANDBOX["임시 비루트 격리 컨테이너 (read_only · network_disabled)"]
            PY["python:3.11-alpine"]
            CPP["frolvlad/alpine-gxx"]
            JVM["ide-jvm-sandbox:latest\n(OpenJDK 17 + Kotlin 1.9.24)"]
        end
    end

    FE -->|"POST /api/jobs · GET /api/jobs/{id}"| NGINX --> WAS
    WAS <-->|"JWT 검증"| SB
    WAS -->|"RPUSH + 분산 Rate Limit"| REDIS
    REDIS -->|"BLPOP FIFO"| WORKER
    WORKER --> PY
    WORKER --> CPP
    WORKER --> JVM
```

---

## 2. 레포지토리 구조

```text
cloud-ide-backend/
├── app/
│   ├── main.py                         # FastAPI 앱 생성, CORS, 라우터·예외 핸들러 등록 (uvicorn app.main:app)
│   ├── core/                           # 환경 변수 설정(config), Redis 클라이언트 생성, 공통 예외(AppError)
│   ├── models/job.py                   # API·Worker 공유 Redis 계약 (큐/작업 키, hash 필드, JobStatus)
│   ├── schemas/job.py                  # 요청 DTO (CodeRequest)
│   ├── api/
│   │   ├── deps.py                     # FastAPI Depends (Supabase 인증 사용자, Redis, 서비스 주입)
│   │   └── routers/                    # health, jobs (/api/jobs, /api/jobs/{job_id}, /api/execute)
│   ├── services/                       # 인증(auth_service), 분산 Rate Limit, 작업 제출·조회(job_service)
│   ├── repositories/job_repository.py  # Redis 큐(list)·작업 상태(hash) 접근 (API·Worker 공용)
│   └── worker/                         # 독립 샌드박스 워커 (python -m app.worker)
│       ├── __main__.py                 # BLPOP FIFO 순차 실행 루프, 종료 시그널 처리
│       ├── processor.py                # 작업 1건 처리 및 상태 전이 (queued → running → completed/timeout/failed)
│       ├── sandbox.py                  # Docker 격리 실행 (비루트, read-only, 네트워크 차단, 리소스 상한)
│       └── languages.py                # 언어별 이미지·리소스 상한·실행 커맨드
├── docs/                               # Phase 2 백엔드 구축·보안·멀티프로젝트 운영 가이드 폴더
│   ├── SERVER_SETUP_GUIDE.md           # OS만 설치된 깡통 서버(Ubuntu) A-to-Z 초기 구축 및 설치 이유 가이드
│   ├── ARCHITECTURE_AND_SECURITY.md    # Redis Queue Producer-Consumer 시퀀스, 권한 분리 및 비루트 샌드박스 설계
│   ├── MULTI_PROJECT_NGINX_GUIDE.md    # AWS 프리티어 1대 EC2 멀티 프로젝트 공존 · 메모리 예산 · Nginx 라우팅 설계
│   ├── OPERATIONS_AND_TROUBLESHOOTING.md # 일상 운영 명령어, SSL 90일 갱신, Docker 정리 및 장애 트러블슈팅
│   └── CHANGELOG.md                    # 백엔드 버전별(v1.0 ~ v2.0) 변경 이력
├── jvm-sandbox/
│   └── Dockerfile                      # OpenJDK 17 + Kotlin 1.9.24 통합 경량 격리 이미지 빌드 정의
├── Dockerfile                          # WAS 및 Worker 공통 Python 3.11 기반 컨테이너 이미지 정의
├── docker-compose.yml                  # Redis + WAS + Worker + Nginx 통합 스택 (컨테이너별 mem_limit 적용)
├── nginx.conf.example                  # HTTPS(443) SSL 종단 및 리버스 프록시 설정 템플릿
├── requirements.txt                    # Python 의존성 (fastapi, uvicorn, docker, pydantic, requests, redis)
├── .env.example                        # 운영 환경 변수 템플릿 (실제 시크릿은 .env로 분리)
├── .gitignore                          # .env, nginx.conf, *.pem, *.key 등 민감 파일 차단
└── README.md                           # 백엔드 메인 요약 및 문서 허브
```

---

## 3. 상세 가이드 문서 (`docs/`)

| 문서 링크 | 수록 내용 상세 |
| :--- | :--- |
| **[1. 깡통 서버(Ubuntu) A-to-Z 구축 가이드 (`docs/SERVER_SETUP_GUIDE.md`)](./docs/SERVER_SETUP_GUIDE.md)** | AWS 보안 그룹(22/80/443), OS 보안 패치, 2GB Swap 메모리, Docker Engine, DuckDNS `crontab` 자동화, Let's Encrypt HTTPS 및 최종 검증 가이드 |
| **[2. 백엔드 아키텍처 및 보안 설계 (`docs/ARCHITECTURE_AND_SECURITY.md`)](./docs/ARCHITECTURE_AND_SECURITY.md)** | Redis Queue Producer-Consumer 시퀀스, API 서버의 Docker 소켓 분리, `CODE_B64`/`STDIN_B64` Command Injection 차단 및 비루트 샌드박스 정책 |
| **[3. 1대 EC2 멀티 프로젝트 Nginx 라우팅 및 자원 예산 (`docs/MULTI_PROJECT_NGINX_GUIDE.md`)](./docs/MULTI_PROJECT_NGINX_GUIDE.md)** | AWS 프리티어 0원 한도 내 다중 프로젝트 공존 전략, 상주 컨테이너 실측 RAM(91.3MB) 다이어트 표 및 공유 Nginx 가상 호스트(`server_name`) 라우팅 템플릿 |
| **[4. 서버 운영 및 트러블슈팅 (`docs/OPERATIONS_AND_TROUBLESHOOTING.md`)](./docs/OPERATIONS_AND_TROUBLESHOOTING.md)** | `docker compose` 일상 운영 치트시트, Let's Encrypt 90일 SSL 갱신, 502/401/타임아웃 및 PowerShell 인코딩 트러블슈팅 |
| **[5. 버전별 변경 이력 (`docs/CHANGELOG.md`)](./docs/CHANGELOG.md)** | `v1.0` ~ `v2.0` (Redis Queue + Worker 전환 및 자원 다이어트) 변경 이력 |
| **[6. 전체 백엔드(Python+Java) 개발·테스트·CI/CD 가이드 (`docs/영광아봐라.md`)](./docs/영광아봐라.md)** | Project 1(FastAPI+Redis) · Project 2(Spring Boot) 로컬 실행·테스트, CI/CD 흐름도 및 EC2 운영 수칙 |

---

## 4. API 명세 요약 (`v2.0`)

1. **`GET /health`**: WAS 및 Redis 연결 상태·현재 대기열 길이(`queue_depth`) 확인
2. **`POST /api/jobs` (`202 Accepted`)**: JWT 검증 + 분산 Rate Limit(15회/분) + 대기열 포화(`503`) 검사 후 Redis FIFO 큐에 등록하고 `{ job_id, status: "queued", queue_position }` 즉시 반환
3. **`GET /api/jobs/{job_id}`**: 소유자(`owner_id`) 검증(`403`) 후 현재 상태(`queued` / `running` / `completed` / `timeout` / `failed`), 대기 순번, `exit_code`, `output`, `execution_time_ms` 반환
4. **`POST /api/execute`**: 기존 동기 호출 클라이언트용 하위 호환 엔드포인트 (내부적으로 Redis 큐 경유)

| 언어 | Docker 이미지 | 메모리 제한 | CPU 제한 | PID 제한 | 타임아웃 |
| :--- | :--- | :---: | :---: | :---: | :---: |
| **Python 3.11** | `python:3.11-alpine` | `128MB` | `0.5 Core` | `32` | `5s` |
| **C++ (GCC)** | `frolvlad/alpine-gxx` | `128MB` | `0.5 Core` | `32` | `5s` |
| **Java 17** | `ide-jvm-sandbox:latest` | `224MB` | `1.0 Core` | `64` | `10s` |
| **Kotlin 1.9** | `ide-jvm-sandbox:latest` | `256MB` | `1.0 Core` | `64` | `12s` |
