# 깡통 서버(Ubuntu) A-to-Z 초기 구축 가이드라인

[← 메인 README로 돌아가기](../README.md)

본 문서는 **OS(Ubuntu 22.04 / 24.04 LTS)만 설치된 완전한 깡통 서버(AWS EC2 등)**를 처음 할당받았을 때부터, **4개 언어(Python · Java · C++ · Kotlin) 비루트 Docker 샌드박스 실행 서버가 HTTPS로 정상 가동될 때까지** 무엇을, 어떤 순서로, **왜(설치 이유)** 설치하고 설정하는지 정리한 단계별 가이드입니다.

---

## 구축 전체 순서 한눈에 보기

```mermaid
flowchart TD
    S0["Step 0. AWS 보안 그룹 포트 개방\n(22, 80, 443만 허용)"]
    S1["Step 1. OS 패키지 최신화 & 기본 도구 설치"]
    S2["Step 2. 2GB Swap 메모리 생성\n(소형 EC2 JVM OOM 방지)"]
    S3["Step 3. Docker Engine & Compose v2 설치\n(코드 격리 실행 핵심 인프라)"]
    S4["Step 4. DuckDNS 연동 & crontab 자동 갱신\n(무료 유동 IP 도메인 매핑)"]
    S5["Step 5. Let's Encrypt SSL 인증서 발급\n(HTTPS 보안 통신 & Mixed Content 해결)"]
    S6["Step 6. 프로젝트 클론 & .env / nginx.conf 구성"]
    S7["Step 7. 4개 언어 샌드박스 이미지 준비\n(Alpine 경량화 & JVM 커스텀 빌드)"]
    S8["Step 8. Docker Compose 스택 기동 & 검증"]

    S0 --> S1 --> S2 --> S3 --> S4 --> S5 --> S6 --> S7 --> S8
```

---

## Step 0. AWS EC2 인스턴스 및 보안 그룹(방화벽) 설정

### 무엇을 설정하는가?
- **추천 사양**: Ubuntu Server 22.04 / 24.04 LTS, `t3.micro` 또는 `t2.micro` (RAM 1GB), 스토리지(EBS) **20GB~30GB**
- **보안 그룹(Security Group) 인바운드 규칙**:

| 포트 | 프로토콜 | 허용 대상 | 개방 이유 |
| :---: | :---: | :--- | :--- |
| **22** | TCP (SSH) | 본인 IP (권장) 또는 필요 시 개방 | 관리자 원격 터미널(SSH) 접속 및 서버 유지보수 |
| **80** | TCP (HTTP) | `0.0.0.0/0` | Let's Encrypt 인증서 발급/갱신 검증 및 HTTPS(443) 자동 리다이렉트 |
| **443** | TCP (HTTPS) | `0.0.0.0/0` | 프론트엔드(CloudFront HTTPS)와의 안전한 API 통신 종단 |

### 왜 FastAPI의 `8000` 포트는 열지 않는가?
- FastAPI(`uvicorn`, 8000번 포트)를 외부에 직접 노출하면 평문(HTTP) 통신으로 JWT 토큰이 탈취될 위험이 있습니다.
- 대신 **Nginx가 443(HTTPS) 포트에서만 외부 요청을 받아 내부 Docker 네트워크의 `was:8000`으로 프록시**하도록 격리하여 공격 표면(Attack Surface)을 최소화합니다.

---

## Step 1. OS 패키지 최신화 및 기본 유틸리티 설치

SSH로 깡통 서버에 접속한 뒤 가장 먼저 OS 보안 패치와 필수 기본 도구를 설치합니다.

```bash
# SSH 접속 예시
ssh -i "<KEY_FILE_PATH>.pem" ubuntu@<EC2_PUBLIC_IP>

# 패키지 목록 갱신 및 보안 업데이트
sudo apt-get update && sudo apt-get upgrade -y

# 필수 기본 유틸리티 설치
sudo apt-get install -y ca-certificates curl gnupg git unzip cron
```

### 왜 설치하는가?
- **`apt upgrade`**: 신규 생성된 OS 이미지의 커널·OpenSSL 등 알려진 보안 취약점을 최신 패치로 제거합니다.
- **`ca-certificates` / `gnupg`**: Docker 공식 저장소 및 HTTPS API 통신 시 SSL 인증서 체인 검증에 필수입니다.
- **`curl` / `git` / `cron`**: 레포지토리 클론(`git`), DuckDNS API 호출(`curl`), 부팅 시 자동 IP 갱신 스케줄러(`cron`) 구동을 위해 필요합니다.

---

## Step 2. Swap 메모리(2GB) 설정 — 소형 EC2 필수 작업

### 왜 설정하는가?
- AWS 프리티어(`t2.micro` / `t3.micro`)의 물리 메모리는 약 **900MB~1GB**에 불과합니다.
- 평소 Docker 데몬·Nginx·FastAPI가 약 400MB를 점유한 상태에서 **Java(`javac`) 또는 Kotlin(`kotlinc`) 컴파일 컨테이너**가 동시에 뜨면 물리 RAM이 순간 부족해져 리눅스 커널(OOM Killer)이 서버 프로세스를 강제 종료시킬 수 있습니다.
- 디스크 일부(2GB)를 가상 메모리(Swap)로 할당해 두면 컴파일 피크 시에도 서버가 뻗지 않고 안정적으로 동작합니다.

```bash
# 2GB 스왑 파일 생성 및 권한 제한 (root만 읽기/쓰기 가능하도록 600 설정)
sudo fallocate -l 2G /swapfile
sudo chmod 600 /swapfile
sudo mkswap /swapfile
sudo swapon /swapfile

# 재부팅 후에도 스왑이 유지되도록 /etc/fstab에 영구 등록
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab

# 스왑 적용 확인 (Swap: 2047MB 표시되면 성공)
free -m
```

---

## Step 3. Docker Engine 및 Docker Compose v2 설치

### 왜 호스트 OS에 Python/JDK/GCC/Kotlin을 직접 설치하지 않고 Docker를 쓰는가?
1. **치명적 보안 격리(Sandbox)**: 사용자가 `rm -rf /`, 포크 폭탄, AWS 메타데이터(`169.254.169.254`) 탈취 등 악성 코드를 입력하더라도 **비루트(`65534:65534`) + `read_only` + `network_disabled` 임시 컨테이너 내부에 갇히며**, 실행이 끝나는 즉시 컨테이너가 강제 삭제되어 호스트 EC2는 전혀 피해를 입지 않습니다.
2. **환경 일관성 및 의존성 충돌 방지**: 4개 언어의 컴파일러 버전(Python 3.11, OpenJDK 17, GCC, Kotlin 1.9)을 호스트 OS 오염 없이 이미지 단위로 독립 관리할 수 있습니다.
3. **인프라 재현성**: `docker-compose.yml` 하나로 WAS·Nginx·DuckDNS를 한 번에 띄우고 서버 재부팅 시(`restart: always`) 자동 복구합니다.

```bash
# Docker 공식 편의 스크립트로 Docker Engine + Compose 플러그인 일괄 설치
curl -fsSL https://get.docker.com -o get-docker.sh
sudo sh get-docker.sh
rm -f get-docker.sh

# 부팅 시 Docker 데몬 자동 시작 활성화
sudo systemctl enable --now docker

# ubuntu 계정이 sudo 없이 docker 명령을 실행할 수 있도록 그룹 추가
sudo usermod -aG docker ubuntu

# 그룹 변경 사항 즉시 반영 (또는 재접속)
newgrp docker

# 설치 확인
docker --version
docker compose version
```

---

## Step 4. DuckDNS 도메인 연동 및 유동 퍼블릭 IP 자동 갱신

### 왜 AWS 탄력적 IP(Elastic IP) 대신 DuckDNS를 쓰는가?
- 비용 절약을 위해 EC2를 자주 중지(Stop)했다가 켜는 운영 환경에서는 **고정 IP(Elastic IP)를 할당하면 시간당 요금이 부과**됩니다.
- 반면 기본 퍼블릭 IP를 쓰면 서버를 껐다 켤 때마다 IP가 바뀝니다.
- 무료 동적 DNS인 **DuckDNS**와 `crontab`을 결합하면 **비용 0원**으로 EC2가 부팅될 때마다 새로운 퍼블릭 IP를 동일한 도메인(`<YOUR_DOMAIN>.duckdns.org`)에 자동 연결할 수 있습니다.

```bash
# 1. IP 갱신 스크립트 생성 (ip= 를 비워두면 DuckDNS가 요청을 보낸 EC2의 현재 퍼블릭 IP를 자동 감지)
cat << 'EOF' > ~/duckdns.sh
#!/bin/bash
curl -s "https://www.duckdns.org/update?domains=<YOUR_DOMAIN>&token=<YOUR_DUCKDNS_TOKEN>&ip=" > ~/duckdns.log 2>&1
EOF

chmod +x ~/duckdns.sh
~/duckdns.sh
cat ~/duckdns.log   # "OK" 출력 시 도메인-IP 연동 완료

# 2. 부팅 직후(@reboot) 및 5분 주기(*/5) 자동 실행 등록
(crontab -l 2>/dev/null | grep -v "duckdns.sh"; echo "@reboot sleep 10 && ~/duckdns.sh"; echo "*/5 * * * * ~/duckdns.sh") | crontab -
```

---

## Step 5. Let's Encrypt (`certbot`) 무료 HTTPS SSL 인증서 발급

### 왜 HTTPS 인증서 발급이 필수인가?
1. **브라우저 Mixed Content 차단 해결**: Phase 1 프론트엔드가 **AWS CloudFront (`https://...`)**로 서비스되므로, 백엔드가 `http://`이면 최신 브라우저가 보안 정책상 API 호출을 원천 차단합니다.
2. **전송 구간 암호화**: 프론트엔드가 헤더에 실어 보내는 `Authorization: Bearer <Supabase JWT>` 토큰과 사용자 소스 코드가 중간자 공격(MITM)으로 도청되지 않도록 TLS 암호화가 필수입니다.

```bash
# Certbot 설치
sudo apt-get install -y certbot

# 80 포트가 비어 있는 상태에서 standalone 모드로 SSL 인증서 발급
sudo certbot certonly --standalone -d <YOUR_DOMAIN>.duckdns.org --agree-tos -m <YOUR_EMAIL> --non-interactive

# 발급된 인증서 경로 확인
sudo ls -la /etc/letsencrypt/live/<YOUR_DOMAIN>.duckdns.org/
# fullchain.pem, privkey.pem 두 파일이 생성되어 있으면 성공
```
*(※ 인증서 유효기간은 90일이며, Nginx 가동 중 갱신 방법은 [`docs/OPERATIONS_AND_TROUBLESHOOTING.md`](./OPERATIONS_AND_TROUBLESHOOTING.md)를 참고하세요.)*

---

## Step 6. 백엔드 레포지토리 클론 및 설정 파일(`.env`, `nginx.conf`) 작성

### 왜 `.env`와 `nginx.conf`를 템플릿에서 복사해 서버에만 두는가?
- Supabase 키, DuckDNS 토큰, 실제 운영 도메인 등 민감 정보를 GitHub 공개 저장소에 올리지 않고, 서버 내부의 `.gitignore` 대상 파일(`.env`, `nginx.conf`)로만 주입하기 위함입니다.

```bash
# 1. Phase 2 백엔드 레포지토리 클론
git clone https://github.com/Solvexa-HQ/cloud-ide-backend.git ~/ide-was
cd ~/ide-was

# 2. 환경 변수 파일(.env) 생성 및 편집
cp .env.example .env
nano .env
```

`.env` 파일에 실제 프로젝트 값을 입력합니다:
```env
SUPABASE_URL=https://<YOUR_PROJECT_ID>.supabase.co
SUPABASE_ANON_KEY=<YOUR_SUPABASE_PUBLISHABLE_ANON_KEY>
ALLOWED_ORIGINS=https://<YOUR_CLOUDFRONT_DOMAIN>.cloudfront.net,http://localhost:5173
DUCKDNS_SUBDOMAIN=<YOUR_DOMAIN>
DUCKDNS_TOKEN=<YOUR_DUCKDNS_TOKEN>
```

```bash
# 3. Nginx 설정 파일 생성 및 실제 도메인 치환
cp nginx.conf.example nginx.conf
sed -i 's/<YOUR_DOMAIN>/<실제_서브도메인>/g' nginx.conf
```

---

## Step 7. 4개 언어 격리 샌드박스 Docker 이미지 사전 준비

### 왜 실행 시점이 아니라 사전에 이미지를 Pull / Build 해두는가?
- 첫 코드 실행 요청 시 Docker Hub에서 수백 MB 이미지를 내려받으면 타임아웃(5~12초)이 발생합니다.
- **Alpine 기반 초경량 이미지**(`python:3.11-alpine`, `frolvlad/alpine-gxx`)를 미리 받아두고, Java 17과 Kotlin 1.9는 **단일 커스텀 이미지(`ide-jvm-sandbox:latest`)**로 통합 빌드해 두어 디스크 용량과 실행 지연 시간을 최소화합니다.

```bash
# 1. Python 3.11 및 C++ GCC 경량 이미지 사전 Pull
docker pull python:3.11-alpine
docker pull frolvlad/alpine-gxx

# 2. OpenJDK 17 + Kotlin 1.9.24 통합 샌드박스 이미지 빌드
docker build -t ide-jvm-sandbox:latest ~/ide-was/jvm-sandbox

# 3. 준비된 3종 샌드박스 이미지 확인
docker images
```

---

## Step 8. 전체 스택 기동 및 단계별 정상 동작 검증

### 1) Docker Compose 백엔드 스택 기동
```bash
cd ~/ide-was
docker compose up -d --build
docker compose ps
```
`ide-was-server`, `ide-was-nginx`, `ide-duckdns` 3개 컨테이너가 모두 `Up` 상태이면 기동 완료입니다.

### 2) HTTPS 헬스 체크 및 보안 차단 검증
```bash
# 1. HTTPS 헬스 체크 (기대값: {"status":"ok","message":"WAS is running"})
curl -s https://<YOUR_DOMAIN>.duckdns.org/health

# 2. 미인증 외부 요청 차단 테스트 (기대값: HTTP 401 Unauthorized)
curl -s -w "\nHTTP:%{http_code}\n" -X POST https://<YOUR_DOMAIN>.duckdns.org/api/execute \
  -H "Content-Type: application/json" \
  -d '{"language":"python","code":"print(1)"}'
```

### 3) 비루트 격리 샌드박스 4개 언어 `stdin` 파이핑 최종 검증
```bash
STDIN_B64=$(printf "10 25\n" | base64 -w0)

# Python 검증 (기대값: 35)
docker run --rm --user 65534:65534 --read-only --cap-drop ALL --security-opt no-new-privileges:true \
  --network none --tmpfs /workspace:rw,exec,nosuid,nodev,size=32m,mode=1777 \
  --tmpfs /tmp:rw,noexec,nosuid,nodev,size=16m,mode=1777 -w /workspace -e HOME=/tmp \
  -e STDIN_B64="$STDIN_B64" \
  -e CODE_B64="$(printf 'a,b=map(int,input().split());print(a+b)' | base64 -w0)" \
  python:3.11-alpine sh -c 'printf "%s" "$CODE_B64" | base64 -d > /workspace/main.py && printf "%s" "$STDIN_B64" | base64 -d > /workspace/input.txt && python3 -I /workspace/main.py < /workspace/input.txt'
```

위 검증까지 통과하면 깡통 서버에서 **운영 수준의 HTTPS 격리 코드 실행 백엔드 구축이 완전히 완료**됩니다!
