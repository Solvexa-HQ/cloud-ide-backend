# AWS 프리티어 1대 EC2 멀티 프로젝트 공존 및 Nginx 라우팅 설계 가이드

[← 메인 README로 돌아가기](../README.md)

본 문서는 **AWS 프리티어(계정 전체 EC2 합산 월 750시간 / EBS 합산 30GB 무료) 한도 내에서 추가 과금 없이 2개 이상의 독립 프로젝트를 동시에 운영**하기 위한 EC2 자원 다이어트 실측 결과와 **Docker 공유 네트워크 + Nginx 가상 호스트(Virtual Host) 라우팅 설계 가이드**입니다.

---

## 1. 왜 물리 EC2 2대 대신 1대 EC2 + Docker 멀티 컨테이너인가?

1. **AWS 프리티어 과금 구조 회피 (월 0원 확정)**:
   - AWS EC2 프리티어 `750시간/월`은 계정 내 모든 인스턴스의 **합산 시간**입니다. 2대를 상시 가동하면 `744 × 2 = 1,488시간`이 되어 매월 초과 요금이 발생합니다.
   - AWS EBS 스토리지 `30GB` 역시 **합산 기준**이며 EC2를 꺼두어도 과금됩니다.
2. **현재 EC2 실측 유휴 자원 활용**:
   - Cloud Web IDE v2.0(Redis Queue + Worker + 메모리 다이어트 적용)의 상주 컨테이너 4종 실측 RAM 합계는 **약 91MB**에 불과하며, CPU 유휴율 98% 이상, 디스크 약 20GB 이상이 남아 있습니다.

---

## 2. Cloud Web IDE 자원 다이어트 실측 및 멀티 프로젝트 메모리 예산표

중복 실행되던 `ide-duckdns` 컨테이너(57MB)를 제거(`crontab ~/duckdns.sh`로 일원화)하고, 모든 컨테이너에 Docker `mem_limit` 상한과 FIFO 순차 실행(동시 샌드박스 1개)을 적용한 **실측 결과**입니다.

| 서비스 / 영역 | Docker `mem_limit` 상한 | 실측 유휴 RAM | 역할 및 비고 |
| :--- | :---: | :---: | :--- |
| **Linux OS + Docker 데몬** | — | ~350 MB | 커널, systemd, dockerd/containerd |
| `ide-was-nginx` | `48 MB` | **6.8 MB** | 멀티 프로젝트 공통 HTTPS(443) 리버스 프록시 |
| `ide-redis-queue` | `48 MB` | **4.2 MB** | `maxmemory 32mb`, 디스크 저장 비활성화 |
| `ide-was-server` | `128 MB` | **47.3 MB** | FastAPI API 게이트웨이 (Docker 소켓 미마운트) |
| `ide-sandbox-worker` | `96 MB` | **32.9 MB** | FIFO 순차 실행 워커 (임시 컨테이너 최대 1개) |
| **Phase 1~2 상주 합계** | **320 MB** | **~91.3 MB** | **가용 RAM ~460 MB + Swap 2,047 MB 확보** |
| **신규 Project 2 예산 (권장)** | **`256 ~ 320 MB`** | ~100~180 MB | 향후 신규 웹/API 프로젝트 컨테이너 할당 가능 |

---

## 3. 멀티 프로젝트 Nginx 가상 호스트 라우팅 아키텍처

```mermaid
flowchart LR
    U1["사용자 A\nhttps://<IDE_DOMAIN>.duckdns.org"]
    U2["사용자 B\nhttps://<PROJECT2_DOMAIN>.duckdns.org"]

    subgraph EC2["단일 AWS 프리티어 EC2 (RAM 1GB + Swap 2GB / EBS 28GB)"]
        subgraph NET["공유 Docker 브리지 네트워크 (solvexa-proxy-net)"]
            NGINX["공유 Nginx Reverse Proxy\n(80→443 SSL 종단 · server_name 분기)"]

            subgraph P1["Project 1: Cloud Web IDE 스택"]
                WAS["ide-was-server:8000\n(mem_limit: 128m)"]
                REDIS["ide-redis-queue:6379\n(mem_limit: 48m)"]
                WORKER["ide-sandbox-worker\n(mem_limit: 96m)"]
            end

            subgraph P2["Project 2: 향후 신규 프로젝트 스택"]
                APP2["project2-app:3000\n(mem_limit: 256m)"]
            end
        end
    end

    U1 --> NGINX
    U2 --> NGINX
    NGINX -->|"server_name: <IDE_DOMAIN>"| WAS
    NGINX -->|"server_name: <PROJECT2_DOMAIN>"| APP2
    WAS <--> REDIS <--> WORKER
```

---

## 4. 향후 신규 프로젝트(Project 2) 추가 시 적용 절차

향후 새로운 프로젝트가 확정되면 아래 4단계만으로 기존 Cloud Web IDE에 영향 없이 안전하게 배포할 수 있습니다.

### Step 1. 공유 Docker 네트워크 생성 (최초 1회)
두 프로젝트의 `docker-compose.yml`이 서로 다른 디렉터리(`~/ide-was`, `~/project2`)에 있더라도 Nginx가 컨테이너 이름으로 통신할 수 있도록 외부 공유 네트워크를 생성합니다:
```bash
docker network create solvexa-proxy-net
```
각 프로젝트의 `docker-compose.yml` 하단에 아래 네트워크 선언을 연결합니다:
```yaml
networks:
  default:
    external: true
    name: solvexa-proxy-net
```

### Step 2. DuckDNS 무료 서브도메인 추가 및 SSL 인증서 발급
DuckDNS 무료 계정은 최대 5개의 서브도메인을 지원합니다. `~/duckdns.sh`의 `domains=`에 콤마(`,`)로 두 번째 도메인을 추가합니다:
```bash
# 예: domains=<IDE_DOMAIN>,<PROJECT2_DOMAIN>
curl -s "https://www.duckdns.org/update?domains=<IDE_DOMAIN>,<PROJECT2_DOMAIN>&token=<YOUR_DUCKDNS_TOKEN>&ip=" > ~/duckdns.log 2>&1

# 신규 도메인 SSL 인증서 발급 (발급 시 잠깐 Nginx 중지 후 재기동)
cd ~/ide-was && docker compose stop nginx
sudo certbot certonly --standalone -d <PROJECT2_DOMAIN>.duckdns.org --agree-tos -m <YOUR_EMAIL> --non-interactive
docker compose start nginx
```

### Step 3. Nginx `nginx.conf`에 가상 호스트(`server` 블록) 추가
기존 `nginx.conf`의 `http { ... }` 블록 안에 신규 프로젝트용 `server` 블록만 추가하면 도메인별로 트래픽이 자동 분리됩니다:

```nginx
    # Project 2: HTTP -> HTTPS 강제 리다이렉트
    server {
        listen 80;
        server_name <PROJECT2_DOMAIN>.duckdns.org;
        return 301 https://$host$request_uri;
    }

    # Project 2: HTTPS(443) 종단 및 신규 프로젝트 컨테이너 라우팅
    server {
        listen 443 ssl;
        server_name <PROJECT2_DOMAIN>.duckdns.org;

        ssl_certificate /etc/letsencrypt/live/<PROJECT2_DOMAIN>.duckdns.org/fullchain.pem;
        ssl_certificate_key /etc/letsencrypt/live/<PROJECT2_DOMAIN>.duckdns.org/privkey.pem;

        location / {
            proxy_pass http://project2-app:3000;
            proxy_set_header Host $host;
            proxy_set_header X-Real-IP $remote_addr;
            proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
            proxy_set_header X-Forwarded-Proto $scheme;
        }
    }
```

### Step 4. 신규 프로젝트 컨테이너 메모리 상한 강제
신규 프로젝트가 메모리 누수로 Cloud Web IDE에 영향을 주지 않도록 반드시 `docker-compose.yml`에 상한을 명시합니다:
```yaml
services:
  project2-app:
    build: .
    container_name: project2-app
    restart: always
    mem_limit: 256m
    memswap_limit: 384m
    expose:
      - "3000"
```
