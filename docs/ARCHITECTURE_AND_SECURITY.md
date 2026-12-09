# 백엔드 아키텍처 및 샌드박스 보안 설계

[← 메인 README로 돌아가기](../README.md)

---

## 1. 요청 처리 파이프라인 (Request Lifecycle)

프론트엔드([`Solvexa-HQ/cloud-web-ide`](https://github.com/Solvexa-HQ/cloud-web-ide))에서 `POST /api/execute` 요청이 들어왔을 때의 전체 검증·격리 실행·파기 흐름입니다.

```mermaid
sequenceDiagram
    actor Client as 프론트엔드 (CloudFront HTTPS)
    participant Nginx as Nginx (443 SSL)
    participant WAS as FastAPI WAS (:8000)
    participant Auth as Supabase Auth (/auth/v1/user)
    participant Docker as 격리 샌드박스 컨테이너

    Client->>Nginx: POST /api/execute (Bearer JWT, language, code, stdin)
    Nginx->>WAS: 내부 Docker 네트워크 프록시 (http://was:8000)
    WAS->>Auth: JWT 토큰 유효성 검증
    alt 토큰 누락 · 위조 · 만료
        Auth-->>WAS: 401 Unauthorized
        WAS-->>Client: 401 Unauthorized 즉시 차단
    else 유효한 사용자 (user_id 확인)
        WAS->>WAS: Rate Limit 검사 (분당 15회 초과 시 429 차단)
        WAS->>WAS: 언어 화이트리스트 · Null Byte · 용량(32KB/16KB) 검사
        WAS->>Docker: 비루트(65534:65534) · read_only · network_disabled 컨테이너 생성<br/>(CODE_B64, STDIN_B64 환경변수로 전달)
        Docker-->>WAS: container.wait(timeout=5~12s) & logs(최대 64KB 절삭)
        WAS->>Docker: finally: container.remove(force=True) 즉시 파기
        WAS-->>Client: 200 OK { exit_code, output, execution_time_ms }
    end
```

---

## 2. 핵심 보안 설계 및 적용 이유

### 1) OS Command Injection 원천 차단 (`CODE_B64` / `STDIN_B64` 환경 변수 분리)
- **위험**: 사용자 코드를 `sh -c "echo {user_code} > main.py"` 형태로 쉘 문자열에 직접 보간하면 따옴표·백틱·세미콜론 이스케이프 취약점으로 명령어 주입이 발생할 수 있습니다.
- **대책**: 코드와 `stdin`을 UTF-8 Base64로 인코딩한 뒤 **쉘 커맨드 문자열에는 단 한 글자도 넣지 않고**, Docker 컨테이너 환경 변수(`CODE_B64`, `STDIN_B64`)로만 주입합니다. 실행되는 커맨드는 100% 고정 상수 문자열이므로 명령어 주입이 구조적으로 불가능합니다.

### 2) 비루트(Non-Root) + 읽기 전용 루트 + 커널 권한 전체 제거
임시 실행 컨테이너에 최소 권한 원칙(Least Privilege)을 적용합니다:

| Docker 실행 옵션 | 설정값 | 적용 이유 (방어 위협) |
| :--- | :--- | :--- |
| **`user`** | `65534:65534` (`nobody`) | 컨테이너 내부 `root` 권한 탈취 및 악용 방지 |
| **`cap_drop`** | `["ALL"]` | Linux 커널 Capability를 이용한 컨테이너 탈출(Container Escape) 차단 |
| **`security_opt`** | `["no-new-privileges:true"]` | `setuid` 바이너리를 통한 권한 상승(Privilege Escalation) 차단 |
| **`read_only`** | `True` | 컨테이너 루트 파일시스템 변조 및 악성 파일 영구 기록 차단 |
| **`tmpfs` (`/workspace`)** | `rw,exec,nosuid,nodev,size=32m,mode=1777` | C++ 컴파일 바이너리 실행 허용하되 최대 32MB로 디스크 폭탄(Disk Filling) 차단 |
| **`tmpfs` (`/tmp`)** | `rw,noexec,nosuid,nodev,size=16m,mode=1777` | JVM 임시 파일용 공간 제공하되 `noexec`로 임시 폴더 바이너리 실행 차단 |
| **`network_disabled`** | `True` | 외부 C2 서버 접속, DDoS 발신, AWS IMDS(`169.254.169.254`) 자격 증명 탈취 원천 차단 |
| **`mem_limit` / `memswap_limit`** | `128m` ~ `320m` (동일값 설정) | 메모리 폭탄 및 Swap 남용으로 인한 호스트 EC2 마비 방지 |
| **`pids_limit`** | `32` ~ `64` | 포크 폭탄(`:(){ :|:& };:`) 프로세스 고갈 공격 차단 |

### 3) 소형 EC2(RAM 1GB)에서 Java/Kotlin 속도를 높이는 JVM 튜닝
- 일반 `javac` / `kotlinc` 실행 시 C2 JIT 컴파일러 워밍업으로 인해 단발성 코드 실행 속도가 느리고 메모리를 과다 점유합니다.
- `-XX:TieredStopAtLevel=1` (C1 컴파일러만 사용) 및 `-Xms`/`-Xmx` 힙 상한 옵션을 적용하여 소형 EC2에서도 **2~4초 이내**로 Java 17 및 Kotlin 1.9 코드가 안정적으로 컴파일·실행되도록 최적화했습니다.
