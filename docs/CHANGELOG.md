# 버전 이력 관리 (Changelog)

[← 메인 README로 돌아가기](../README.md)

---

## v2.0 (현재 버전)
**Redis FIFO 대기열(`redis:7-alpine`) + 독립 비동기 Worker 분리, EC2 자원 다이어트 및 멀티 프로젝트 Nginx 설계 문서화**
1. **Redis Queue + Producer/Consumer 비동기 아키텍처 전환 (`app/main.py`, `app/worker.py`)**
   - `POST /api/jobs` (`202 Accepted`, 대기 순번 `queue_position` 반환) 및 `GET /api/jobs/{job_id}` (소유자 검증 `403` 포함) 비동기 큐 API 신설. (기존 `POST /api/execute`도 내부적으로 Redis 큐를 경유하는 하위 호환 유지)
   - 대량 요청 폭주 시 대기열 상한(`MAX_QUEUE_SIZE=20`) 초과 요청에 `503 Service Unavailable` Backpressure를 적용하고, 독립 워커(`ide-sandbox-worker`)가 FIFO 순서대로 **최대 1개 컨테이너만 순차 실행**하여 소형 EC2 OOM 원천 차단.
   - 분산 Rate Limiting을 Redis 원자적 카운터(`INCR` + `EXPIRE`)로 전환하고, 외부 트래픽을 받는 `was` 컨테이너에서 `/var/run/docker.sock` 권한을 완전히 제거해 보안 격리 강화.
2. **EC2 자원 다이어트 적용 (상주 컨테이너 4종 실측 총 91.3MB 달성)**
   - `crontab ~/duckdns.sh`와 중복 실행되던 `ide-duckdns` 컨테이너(57MB) 제거.
   - 모든 상주 컨테이너에 `mem_limit` 강제 (`nginx: 48m`, `redis: 48m`, `was: 128m`, `worker: 96m`) → 가용 RAM ~460MB + Swap 2GB 확보.
3. **멀티 프로젝트 Nginx 라우팅 가이드 신설 (`docs/MULTI_PROJECT_NGINX_GUIDE.md`)**
   - AWS 프리티어(EC2 합산 750h / EBS 합산 30GB) 내에서 단일 EC2에 복수 프로젝트를 0원으로 공존시키는 공유 Docker 네트워크 및 Nginx `server_name` 라우팅 설계 문서화.

---

## v1.1
**깡통 서버(Ubuntu) A-to-Z 초기 구축 가이드 및 `docs/` 문서 체계화**
1. **`docs/SERVER_SETUP_GUIDE.md` 작성**
   - OS만 설치된 깡통 EC2 서버에서 보안 그룹(22/80/443), OS 보안 패치, 2GB Swap 메모리, Docker Engine, DuckDNS 유동 IP 자동 갱신, Let's Encrypt SSL 인증서, 4개 언어 샌드박스 이미지 빌드 및 검증까지 모든 설치 절차와 **설치 이유**를 순차적으로 문서화.
2. **`docs/ARCHITECTURE_AND_SECURITY.md` 작성**
   - Nginx → FastAPI WAS → Supabase JWT 검증 → 비루트 Docker 샌드박스 시퀀스 다이어그램 및 각 Docker 보안 옵션(`user`, `cap_drop`, `read_only`, `tmpfs`, `network_disabled`)의 방어 원리 상세 정리.
3. **`docs/OPERATIONS_AND_TROUBLESHOOTING.md` 작성**
   - 일상 운영 명령어, SSL 90일 갱신, 안전한 Docker 캐시 정리 및 502/401/타임아웃 트러블슈팅 정리.

---

## v1.0 (초기 분리 버전)
- AWS EC2 내부에만 존재하던 백엔드 WAS 및 Docker 인프라 코드를 **Phase 2 전용 레포지토리(`Solvexa-HQ/cloud-ide-backend`)**로 정식 분리.
- Python 3.11, Java 17 (OpenJDK), C++ (GCC), Kotlin 1.9 4개 언어 비루트·읽기전용 격리 컨테이너 실행 지원.
- 표준 입력(`stdin`, 최대 `16KB`) 파이핑 및 실행 시간(`execution_time_ms`) 측정 API 구현.
- Supabase JWT 토큰 검증(`401`), 사용자별 분당 15회 Rate Limiting(`429`), 환경변수(`CODE_B64`/`STDIN_B64`) 기반 Command Injection 원천 차단 및 `.env.example`/`nginx.conf.example` 시크릿 분리 적용.
