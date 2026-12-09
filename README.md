# Solvexa-HQ | Cloud IDE Backend & Sandbox (`cloud-ide-backend`)

> **[Solvexa-HQ 메인 프로젝트 허브 (`solvexa-platform`)](https://github.com/Solvexa-HQ/solvexa-platform) — Phase 2: Backend Execution Engine & Infrastructure**  
> [Phase 1: Cloud Web IDE (`cloud-web-ide`)](https://github.com/Solvexa-HQ/cloud-web-ide)에서 전송한 사용자 코드를 **격리된 비루트(Non-Root) Docker 샌드박스**에서 안전하게 실행하고 표준 입력(`stdin`), 실행 출력(`output`), 종료 코드(`exit_code`) 및 실행 시간(`execution_time_ms`)을 반환하는 AWS EC2 백엔드 서버 및 인프라 관리 레포지토리입니다.

---

## 1. 프로젝트 개요 및 역할

기존에는 AWS EC2 인스턴스 내부에만 존재하던 실행 서버(`FastAPI WAS`), 언어별 Docker 샌드박스 이미지, Nginx HTTPS 리버스 프록시, DuckDNS 동적 IP 연동 설정을 코드 기반(Infrastructure as Code)으로 체계적으로 관리하기 위해 **Phase 2 전용 레포지토리**로 분리했습니다.

### 전체 백엔드 아키텍처

```mermaid
flowchart LR
    FE["Phase 1: Cloud Web IDE\n(CloudFront / S3 Frontend)"]
    SB["Supabase Auth\n(/auth/v1/user JWT 검증)"]
    DDNS["DuckDNS\n(EC2 유동 퍼블릭 IP 매핑)"]

    subgraph EC2["AWS EC2 (Docker Compose Stack)"]
        NGINX["Nginx Reverse Proxy\n(80→443 HTTPS SSL 종단)"]
        WAS["FastAPI WAS Server\n(JWT 인증 · Rate Limit · 검증)"]
        DOCKER["Docker Daemon\n(/var/run/docker.sock)"]

        subgraph SANDBOX["임시 격리 컨테이너 (비루트 · read_only · network_disabled)"]
            PY["python:3.11-alpine"]
            CPP["frolvlad/alpine-gxx"]
            JVM["ide-jvm-sandbox:latest\n(OpenJDK 17 + Kotlin 1.9.24)"]
        end
    end

    FE -->|"POST /api/execute\n(Bearer JWT + code + stdin)"| DDNS
    DDNS --> NGINX --> WAS
    WAS <-->|"JWT 유효성 검증"| SB
    WAS -->|"CODE_B64 · STDIN_B64 환경변수 전달"| DOCKER
    DOCKER --> PY
    DOCKER --> CPP
    DOCKER --> JVM
```

---

## 2. 레포지토리 구조

```text
cloud-ide-backend/
├── app/
│   └── main.py              # FastAPI WAS 서버 (JWT 인증, Rate Limit, 4개 언어 Docker 샌드박스 실행)
├── jvm-sandbox/
│   └── Dockerfile           # OpenJDK 17 + Kotlin 1.9.24 통합 경량 격리 이미지 빌드 정의
├── Dockerfile               # FastAPI WAS 컨테이너 이미지 빌드 정의
├── docker-compose.yml       # WAS + Nginx(HTTPS) + DuckDNS 통합 오케스트레이션 (환경 변수 기반)
├── nginx.conf.example       # HTTPS(443) SSL 종단 및 리버스 프록시 설정 템플릿
├── requirements.txt         # Python 백엔드 의존성 패키지 버전 고정
├── .env.example             # 운영 환경 변수 템플릿 (실제 키/토큰은 .env로 분리하여 Git 제외)
├── .gitignore               # .env, nginx.conf, *.pem, *.key 등 보안 민감 파일 차단
└── README.md                # 백엔드 아키텍처, API 명세 및 EC2 배포 가이드
```

---

## 3. API 명세

### 1) 헬스 체크 (`GET /health`)
- **응답 예시 (`200 OK`)**:
  ```json
  { "status": "ok", "message": "WAS is running" }
  ```

### 2) 코드 격리 실행 (`POST /api/execute`)
- **필수 헤더**:
  - `Authorization: Bearer <Supabase_JWT_Access_Token>`
  - `Content-Type: application/json`
- **요청 본문 (Request Body)**:
  ```json
  {
    "language": "python",
    "code": "a, b = map(int, input().split())\nprint(a + b)",
    "stdin": "10 25\n"
  }
  ```
  - 지원 언어(`language`): `python` | `java` | `cpp` | `kotlin`
  - 용량 제한: `code` 최대 `32KB`, `stdin` 최대 `16KB` (초과 시 `413 Payload Too Large`)
- **응답 본문 (Response Body, `200 OK`)**:
  ```json
  {
    "exit_code": 0,
    "output": "35\n",
    "execution_time_ms": 148
  }
  ```
- **주요 오류 코드**:
  - `401 Unauthorized`: JWT 토큰 누락, 만료 또는 위조
  - `413 Payload Too Large`: 코드(`32KB`) 또는 `stdin`(`16KB`) 크기 초과
  - `429 Too Many Requests`: 사용자당 분당 최대 15회 실행 제한 초과
  - `exit_code: 124`: 무한 루프 등으로 인한 언어별 실행 시간 제한 초과 (`5s` ~ `12s`)

---

## 4. 지원 언어별 샌드박스 리소스 및 보안 정책

모든 컨테이너는 **비루트(`user="65534:65534"`), 읽기 전용 루트(`read_only=True`), 커널 권한 전체 제거(`cap_drop=["ALL"]`), 권한 상승 금지(`no-new-privileges:true`), 네트워크 차단(`network_disabled=True`)** 상태로 실행되며, 종료 또는 타임아웃 시 즉시 강제 삭제됩니다.

| 언어 | Docker 이미지 | 메모리 제한 | CPU 제한 | PID 제한 | 타임아웃 |
| :--- | :--- | :---: | :---: | :---: | :---: |
| **Python 3.11** | `python:3.11-alpine` | `128MB` | `0.5 Core` | `32` | `5s` |
| **C++ (GCC)** | `frolvlad/alpine-gxx` | `128MB` | `0.5 Core` | `32` | `5s` |
| **Java 17** | `ide-jvm-sandbox:latest` | `256MB` | `1.0 Core` | `64` | `10s` |
| **Kotlin 1.9** | `ide-jvm-sandbox:latest` | `320MB` | `1.0 Core` | `64` | `12s` |

### 핵심 보안 방어 원리
1. **OS Command Injection 원천 차단**: 사용자 코드와 `stdin`을 쉘 명령어 문자열에 보간하지 않고 Base64 환경 변수(`CODE_B64`, `STDIN_B64`)로만 전달하여 완전히 고정된 상수 커맨드만 실행합니다.
2. **출력 폭탄(Log Flooding / OOM) 방지**: 컨테이너 출력 로그가 `64KB`를 초과하면 즉시 절삭합니다.
3. **디스크 폭탄(Disk Filling) 방지**: 루트 파일시스템을 `read_only`로 잠그고, `/workspace`(32MB)와 `/tmp`(16MB, `noexec`)만 메모리 기반 `tmpfs`로 마운트합니다.

---

## 5. AWS EC2 배포 및 실행 가이드

```bash
# 1. 레포지토리 클론 및 이동
git clone https://github.com/Solvexa-HQ/cloud-ide-backend.git
cd cloud-ide-backend

# 2. 환경 변수(.env) 및 Nginx 설정 파일 생성
cp .env.example .env
cp nginx.conf.example nginx.conf
# .env에 SUPABASE_URL, SUPABASE_ANON_KEY, ALLOWED_ORIGINS, DUCKDNS_* 입력
# nginx.conf의 <YOUR_DOMAIN>을 실제 DuckDNS 도메인으로 수정

# 3. 기본 언어 샌드박스 이미지 준비 (Python, C++ Pull + Java/Kotlin 커스텀 이미지 빌드)
docker pull python:3.11-alpine
docker pull frolvlad/alpine-gxx
docker build -t ide-jvm-sandbox:latest ./jvm-sandbox

# 4. WAS + Nginx + DuckDNS 스택 기동
docker compose up -d --build
```
