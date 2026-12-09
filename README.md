# Solvexa-HQ | Cloud IDE Backend & Sandbox (`cloud-ide-backend`)

> **[Solvexa-HQ 메인 프로젝트 허브 (`solvexa-platform`)](https://github.com/Solvexa-HQ/solvexa-platform) — Phase 2: Backend Execution Engine & Infrastructure**  
> [Phase 1: Cloud Web IDE (`cloud-web-ide`)](https://github.com/Solvexa-HQ/cloud-web-ide)에서 전송한 사용자 코드를 **격리된 비루트(Non-Root) Docker 샌드박스**에서 안전하게 실행하고 표준 입력(`stdin`), 실행 출력(`output`), 종료 코드(`exit_code`) 및 실행 시간(`execution_time_ms`)을 반환하는 AWS EC2 백엔드 서버 및 인프라 관리 레포지토리입니다.

---

## 1. 프로젝트 개요 및 아키텍처

기존에는 AWS EC2 인스턴스 내부에만 존재하던 실행 서버(`FastAPI WAS`), 언어별 Docker 샌드박스 이미지, Nginx HTTPS 리버스 프록시, DuckDNS 동적 IP 연동 설정을 코드 기반(Infrastructure as Code)으로 체계적으로 관리하기 위해 **Phase 2 전용 레포지토리**로 분리했습니다.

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
│   └── main.py                         # FastAPI WAS 서버 (JWT 인증, Rate Limit, 4개 언어 Docker 샌드박스 실행)
├── docs/                               # Phase 2 백엔드 구축·보안·운영 상세 가이드 문서 폴더
│   ├── SERVER_SETUP_GUIDE.md           # OS만 설치된 깡통 서버(Ubuntu) A-to-Z 초기 구축 및 설치 이유 가이드
│   ├── ARCHITECTURE_AND_SECURITY.md    # 요청 처리 시퀀스, OS Command Injection 차단 및 비루트 샌드박스 보안 설계
│   ├── OPERATIONS_AND_TROUBLESHOOTING.md # 일상 운영 명령어, SSL 90일 갱신, Docker 정리 및 장애 트러블슈팅
│   └── CHANGELOG.md                    # 백엔드 버전별(v1.0 ~ v1.1) 변경 이력
├── jvm-sandbox/
│   └── Dockerfile                      # OpenJDK 17 + Kotlin 1.9.24 통합 경량 격리 이미지 빌드 정의
├── Dockerfile                          # FastAPI WAS 컨테이너 이미지 빌드 정의
├── docker-compose.yml                  # WAS + Nginx(HTTPS) + DuckDNS 통합 오케스트레이션 (환경 변수 기반)
├── nginx.conf.example                  # HTTPS(443) SSL 종단 및 리버스 프록시 설정 템플릿
├── requirements.txt                    # Python 백엔드 의존성 패키지 버전 고정
├── .env.example                        # 운영 환경 변수 템플릿 (실제 키/토큰은 .env로 분리하여 Git 제외)
├── .gitignore                          # .env, nginx.conf, *.pem, *.key 등 보안 민감 파일 차단
└── README.md                           # 백엔드 메인 요약 및 문서 허브
```

---

## 3. 상세 가이드 문서 (`docs/`)

깡통 Ubuntu 서버를 처음부터 끝까지 세팅하는 방법과 각 설치 항목의 이유, 보안 설계 및 운영 가이드는 아래 전용 문서에 상세히 정리되어 있습니다.

| 문서 링크 | 수록 내용 상세 |
| :--- | :--- |
| **[1. 깡통 서버(Ubuntu) A-to-Z 구축 가이드 (`docs/SERVER_SETUP_GUIDE.md`)](./docs/SERVER_SETUP_GUIDE.md)** | AWS 보안 그룹(22/80/443), OS 보안 패치, **2GB Swap 메모리(JVM OOM 방지)**, **Docker Engine**, **DuckDNS 유동 IP 자동화**, **Let's Encrypt HTTPS**, 4개 언어 이미지 준비 및 최종 검증까지 **순서와 설치 이유** 해설 |
| **[2. 백엔드 아키텍처 및 보안 설계 (`docs/ARCHITECTURE_AND_SECURITY.md`)](./docs/ARCHITECTURE_AND_SECURITY.md)** | 요청 처리 시퀀스 다이어그램, `CODE_B64`/`STDIN_B64` Command Injection 원천 차단 원리, 비루트(`65534:65534`)·`read_only`·`cap_drop ALL`·`tmpfs` 각 옵션의 방어 역할 |
| **[3. 서버 운영 및 트러블슈팅 (`docs/OPERATIONS_AND_TROUBLESHOOTING.md`)](./docs/OPERATIONS_AND_TROUBLESHOOTING.md)** | `docker compose` 일상 운영 치트시트, Let's Encrypt 90일 SSL 갱신, 안전한 Docker 캐시 정리 및 502/401/타임아웃 트러블슈팅 |
| **[4. 버전별 변경 이력 (`docs/CHANGELOG.md`)](./docs/CHANGELOG.md)** | `v1.0` 초기 백엔드 분리부터 현재 `v1.1`까지의 변경 이력 |
| **[5. Phase 1 프론트엔드 Web IDE (`Solvexa-HQ/cloud-web-ide`)](https://github.com/Solvexa-HQ/cloud-web-ide)** | React + CodeMirror 6 기반 크로스플랫폼 Web IDE 및 코딩 문제 20종 프론트엔드 레포지토리 |

---

## 4. API 명세 요약

### 1) 헬스 체크 (`GET /health`)
- 응답 (`200 OK`): `{ "status": "ok", "message": "WAS is running" }`

### 2) 코드 격리 실행 (`POST /api/execute`)
- **필수 헤더**: `Authorization: Bearer <Supabase_JWT_Access_Token>`, `Content-Type: application/json`
- **요청 예시**:
  ```json
  {
    "language": "python",
    "code": "a, b = map(int, input().split())\nprint(a + b)",
    "stdin": "10 25\n"
  }
  ```
- **응답 예시 (`200 OK`)**:
  ```json
  {
    "exit_code": 0,
    "output": "35\n",
    "execution_time_ms": 148
  }
  ```

| 언어 | Docker 이미지 | 메모리 제한 | CPU 제한 | PID 제한 | 타임아웃 |
| :--- | :--- | :---: | :---: | :---: | :---: |
| **Python 3.11** | `python:3.11-alpine` | `128MB` | `0.5 Core` | `32` | `5s` |
| **C++ (GCC)** | `frolvlad/alpine-gxx` | `128MB` | `0.5 Core` | `32` | `5s` |
| **Java 17** | `ide-jvm-sandbox:latest` | `256MB` | `1.0 Core` | `64` | `10s` |
| **Kotlin 1.9** | `ide-jvm-sandbox:latest` | `320MB` | `1.0 Core` | `64` | `12s` |

---

## 5. 빠른 시작 (이미 Docker·SSL이 준비된 서버 기준)

> 처음부터 깡통 서버를 세팅하는 경우 **[`docs/SERVER_SETUP_GUIDE.md`](./docs/SERVER_SETUP_GUIDE.md)** 를 순서대로 따라 진행하세요.

```bash
git clone https://github.com/Solvexa-HQ/cloud-ide-backend.git ~/ide-was
cd ~/ide-was
cp .env.example .env && cp nginx.conf.example nginx.conf
docker pull python:3.11-alpine && docker pull frolvlad/alpine-gxx
docker build -t ide-jvm-sandbox:latest ./jvm-sandbox
docker compose up -d --build
```
