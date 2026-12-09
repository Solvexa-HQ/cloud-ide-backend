# 버전 이력 관리 (Changelog)

[← 메인 README로 돌아가기](../README.md)

---

## v1.1 (현재 버전)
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
