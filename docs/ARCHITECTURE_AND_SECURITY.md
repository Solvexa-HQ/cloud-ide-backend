# 백엔드 아키텍처 및 샌드박스 보안 설계 (`v2.0` Redis Queue + Worker)

[← 메인 README로 돌아가기](../README.md)

---

## 1. 비동기 큐 기반 요청 처리 파이프라인 (Producer-Consumer Architecture)

`v2.0`부터 외부 트래픽을 받는 **API 게이트웨이(`was`)**와 실제 Docker 컨테이너를 실행하는 **샌드박스 워커(`worker`)**를 **Redis FIFO 큐(`ide:exec:queue`)**로 완전 분리했습니다.

- **대량 동시 요청 제어 (Backpressure & FIFO)**: 수십 건의 요청이 동시에 몰려도 워커가 **한 번에 1개 컨테이너만 순차(FIFO) 실행**하므로 소형 EC2에서 OOM(메모리 부족)이 발생하지 않으며, 대기열이 20건을 초과하면 `503 Service Unavailable`로 서버를 보호합니다.
- **권한 분리(Privilege Separation)**: 외부 인터넷에 노출된 `was` 컨테이너는 **`/var/run/docker.sock` 마운트 권한을 완전히 제거**하여 API 서버 침해 시에도 호스트 Docker 데몬 접근을 차단했습니다.

```mermaid
sequenceDiagram
    actor Client as 프론트엔드 (CloudFront HTTPS)
    participant Nginx as Nginx (443 SSL / 48m)
    participant WAS as FastAPI Gateway (was / 128m, Docker 소켓 없음)
    participant Auth as Supabase Auth (/auth/v1/user)
    participant Redis as Redis Queue (redis:7-alpine / 48m)
    participant Worker as Sandbox Worker (worker / 96m, FIFO)
    participant Docker as 임시 격리 컨테이너 (비루트 · read_only)

    Client->>Nginx: POST /api/jobs (Bearer JWT, language, code, stdin)
    Nginx->>WAS: http://was:8000/api/jobs
    WAS->>Auth: JWT 토큰 검증 (실패 시 401 차단)
    WAS->>Redis: 분산 Rate Limit (INCR, 분당 15회 초과 시 429)
    WAS->>Redis: LLEN 검사 (20건 초과 시 503) -> HSET + RPUSH
    WAS-->>Client: 202 Accepted { job_id, status: "queued", queue_position }

    loop 완료 시까지 350ms 폴링
        Client->>WAS: GET /api/jobs/{job_id} (소유자 owner_id 검증)
        WAS->>Redis: HGETALL ide:job:{job_id}
        WAS-->>Client: { status: queued|running|completed, queue_position, output, execution_time_ms }
    end

    Worker->>Redis: BLPOP ide:exec:queue (FIFO 1건씩 순차 소비)
    Worker->>Redis: HSET status="running"
    Worker->>Docker: 비루트(65534:65534) · read_only · network_disabled 실행
    Docker-->>Worker: wait(timeout) & logs (64KB 절삭)
    Worker->>Docker: finally: container.remove(force=True)
    Worker->>Redis: HSET status="completed", exit_code, output, execution_time_ms
```

---

## 2. 핵심 보안 설계 및 적용 이유

### 1) API 게이트웨이(`was`)와 Docker 소켓 권한 분리
- 기존 단일 서버 구조에서는 HTTP 요청 파싱·인증 프로세스가 `/var/run/docker.sock`을 직접 보유하고 있었습니다.
- `v2.0`에서는 `was`(Producer)에서 Docker 소켓을 제거하고 오직 내부 Redis 큐에만 작업을 적재하며, 외부 포트가 없는 내부 `worker`(Consumer)만 Docker 소켓을 사용해 샌드박스를 제어합니다.

### 2) OS Command Injection 원천 차단 (`CODE_B64` / `STDIN_B64` 환경 변수 분리)
- 코드와 `stdin`을 UTF-8 Base64로 인코딩한 뒤 쉘 커맨드 문자열에 보간하지 않고 Docker 컨테이너 환경 변수(`CODE_B64`, `STDIN_B64`)로만 주입합니다.

### 3) 비루트(Non-Root) + 읽기 전용 루트 + 커널 권한 전체 제거
| Docker 실행 옵션 | 설정값 | 적용 이유 (방어 위협) |
| :--- | :--- | :--- |
| **`user`** | `65534:65534` (`nobody`) | 컨테이너 내부 `root` 권한 탈취 및 악용 방지 |
| **`cap_drop`** | `["ALL"]` | Linux 커널 Capability를 이용한 컨테이너 탈출 차단 |
| **`security_opt`** | `["no-new-privileges:true"]` | `setuid` 바이너리를 통한 권한 상승 차단 |
| **`read_only`** | `True` | 컨테이너 루트 파일시스템 변조 차단 |
| **`tmpfs` (`/workspace`, `/tmp`)** | `32m (exec)` / `16m (noexec)` | 디스크 폭탄(Disk Filling) 차단 |
| **`network_disabled`** | `True` | 외부 C2 접속 및 AWS IMDS(`169.254.169.254`) 탈취 차단 |
| **`mem_limit` / `pids_limit`** | `128m~256m` / `32~64` | 메모리 폭탄(OOM) 및 포크 폭탄 차단 |

### 4) 소형 EC2(RAM 1GB) JVM 컴파일 최적화
- `-XX:TieredStopAtLevel=1` (C1 컴파일러만 사용) 및 `-Xms`/`-Xmx` 힙 상한 옵션을 적용하여 Java 17(`224MB`)과 Kotlin 1.9(`256MB`)가 소형 EC2에서도 안정적으로 컴파일·실행되도록 튜닝했습니다.
