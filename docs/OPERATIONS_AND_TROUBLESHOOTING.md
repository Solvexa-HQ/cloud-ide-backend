# 서버 운영 명령어 및 트러블슈팅 가이드

[← 메인 README로 돌아가기](../README.md)

---

## 1. 일상 운영 명령어 치트시트

```bash
# 실행 중인 백엔드 스택(WAS, Nginx, DuckDNS) 상태 확인
cd ~/ide-was && docker compose ps

# FastAPI WAS 실시간 로그 확인
docker logs -f ide-was-server

# Nginx 리버스 프록시 로그 확인 (401/429/502 에러 추적 시 유용)
docker logs -f ide-was-nginx

# 코드 수정 후 WAS 컨테이너만 무중단에 가깝게 재빌드 및 재기동
cd ~/ide-was && docker compose up -d --build was

# 호스트 메모리·스왑 및 디스크 잔여 용량 점검
free -m && df -h
```

---

## 2. 주기적 유지보수 작업

### 1) Let's Encrypt SSL 인증서 갱신 (90일 만료 전)
Nginx가 80 포트를 점유하고 있으므로, 갱신 시 잠깐 Nginx를 중지한 뒤 갱신하고 재기동합니다:
```bash
cd ~/ide-was
docker compose stop nginx
sudo certbot renew
docker compose start nginx
```

### 2) 미사용 Docker 빌드 캐시 및 잔여 컨테이너 정리
자주 `docker compose up -d --build`를 반복하면 이전 레이어가 디스크를 차지할 수 있습니다.
*(주의: `python:3.11-alpine`, `frolvlad/alpine-gxx`, `ide-jvm-sandbox:latest` 이미지는 평상시 실행 중인 컨테이너가 없으므로 **`-a` 옵션을 붙인 `docker image prune -a`는 실행하지 마세요!**)*
```bash
# 안전한 댕글링(dangling) 레이어 및 빌드 캐시만 정리
docker image prune -f
docker builder prune -f
```

---

## 3. 주요 트러블슈팅 (Troubleshooting)

### Case 1. EC2를 껐다 켠 뒤 도메인 접속이 안 되거나 `ERR_CONNECTION_TIMED_OUT` 발생
- **원인**: EC2 재시작 시 새 퍼블릭 IP가 할당되었으나 DuckDNS 갱신 전이거나, `crontab`이 미등록된 경우.
- **점검 및 해결**:
  ```bash
  ~/duckdns.sh
  cat ~/duckdns.log   # "OK" 출력 확인
  crontab -l          # @reboot 및 */5 항목 존재 여부 확인
  ```

### Case 2. Nginx에서 `502 Bad Gateway` 반환
- **원인**: `ide-was-server` 컨테이너가 문법 오류 또는 의존성 누락으로 크래시되어 `was:8000`에 연결할 수 없음.
- **점검 및 해결**:
  ```bash
  docker logs --tail 50 ide-was-server
  ```

### Case 3. `POST /api/execute` 호출 시 `401 Unauthorized` 반환
- **원인**:
  1. 프론트엔드가 `Authorization: Bearer <JWT>` 헤더를 보내지 않았거나(CloudFront 구버전 캐시),
  2. 서버 `.env` 파일의 `SUPABASE_URL` / `SUPABASE_ANON_KEY`가 누락됨.
- **점검 및 해결**:
  ```bash
  docker exec ide-was-server env | grep SUPABASE
  ```

### Case 4. Java / Kotlin 실행 시 타임아웃(`exit_code: 124`) 또는 메모리 부족
- **원인**: 호스트 EC2에 Swap 메모리가 설정되어 있지 않거나, `ide-jvm-sandbox:latest` 이미지가 삭제되어 새로 빌드해야 하는 상태.
- **점검 및 해결**:
  ```bash
  free -m                         # Swap 2047MB 활성화 여부 확인
  docker images | grep jvm        # ide-jvm-sandbox:latest 존재 확인
  ```

### Case 5. `/health`와 `OPTIONS`는 200인데 브라우저에서 즉시(~100ms) 네트워크/CORS 오류가 나는 문제
- **증상**: EC2가 정상 기동 중이고 프리플라이트(`OPTIONS`)도 `200 OK`인데, 실제 `POST /api/execute` 요청 시 브라우저에서 약 100ms 만에 네트워크 오류(CORS 차단)로 실패.
- **원인**:
  - Windows PowerShell 5.1의 텍스트 파이프(`Get-Content | ssh ... bash`)로 UTF-8 한글 주석이 포함된 `app/main.py`를 전송할 때 CP949 인코딩 변환으로 줄바꿈이 깨져, 다음 줄 코드(`lang = req.language.strip().lower()`)가 주석 안으로 말려 들어가면서 `NameError`(`HTTP 500`)가 발생함.
  - FastAPI에서 미처리 예외로 500 에러가 발생하면 `CORSMiddleware` 헤더가 누락되어 브라우저가 네트워크 오류로 차단함.
- **해결 및 재발 방지**:
  - Windows에서 서버로 파일 반영 시 텍스트 파이프 대신 **`git pull`** 또는 **원본 UTF-8 바이트를 보존하는 `scp`**로 전송 후 `docker compose up -d --build was` 재기동.
  - 장애 진단 시 반드시 `docker logs --tail 50 ide-was-server`로 Python Traceback 존재 여부를 우선 확인.
