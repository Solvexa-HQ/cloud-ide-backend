"""사용자 코드를 격리된 Docker 컨테이너에서 실행한다.

사용자 코드는 신뢰할 수 없는 입력이다. 아래 격리 옵션(비루트, 읽기 전용 FS, 네트워크 차단,
capability 제거, 메모리/CPU/PID 상한)은 보안 정책이므로 임의로 완화하지 않는다.
"""
import time
from dataclasses import dataclass

import docker

from app.core import config
from app.worker.languages import LanguageConfig


@dataclass(frozen=True)
class SandboxResult:
    exit_code: int
    output: str
    elapsed_ms: int


class SandboxTimeoutError(Exception):
    def __init__(self, elapsed_ms: int) -> None:
        super().__init__(f"sandbox timed out after {elapsed_ms}ms")
        self.elapsed_ms = elapsed_ms


class SandboxExecutionError(Exception):
    """시간 초과 이외의 실행 실패. 원인 예외는 __cause__로 연결된다."""

    def __init__(self, elapsed_ms: int) -> None:
        super().__init__(f"sandbox execution failed after {elapsed_ms}ms")
        self.elapsed_ms = elapsed_ms


def _truncate_output(raw_logs: bytes) -> str:
    if len(raw_logs) > config.MAX_OUTPUT_BYTES:
        return (
            raw_logs[: config.MAX_OUTPUT_BYTES].decode("utf-8", errors="replace")
            + f"\n\n... [보안 정책: 출력 크기 제한({config.MAX_OUTPUT_BYTES // 1024}KB) 초과로 이하 생략됨]"
        )
    return raw_logs.decode("utf-8", errors="replace")


def _is_timeout(error: Exception) -> bool:
    # docker SDK의 wait(timeout=...)은 requests의 ReadTimeout 계열을 올린다.
    # TODO: 문자열 매칭 대신 예외 타입으로 판정하도록 개선 필요(기존 동작 유지).
    message = str(error)
    return "Read timed out" in message or "timed out" in message.lower()


def run_in_sandbox(
    docker_client: docker.DockerClient,
    lang_config: LanguageConfig,
    code_b64: str,
    stdin_b64: str,
) -> SandboxResult:
    """컨테이너를 실행하고 결과를 반환한다. 성공/실패/시간 초과와 무관하게 컨테이너는 항상 제거된다."""
    timeout_sec = lang_config.get("timeout", 5)
    container = None
    start_time = time.perf_counter()
    try:
        container = docker_client.containers.run(
            image=lang_config["image"],
            command=lang_config["cmd"],
            environment={
                "CODE_B64": code_b64,
                "STDIN_B64": stdin_b64,
                "HOME": "/tmp",
                "TMPDIR": "/tmp",
            },
            working_dir="/workspace",
            user="65534:65534",                         # 비루트(nobody) 실행
            read_only=True,                             # 루트 파일시스템 쓰기 차단
            tmpfs={
                "/workspace": "rw,exec,nosuid,nodev,size=32m,mode=1777",
                "/tmp": "rw,noexec,nosuid,nodev,size=16m,mode=1777",
            },
            cap_drop=["ALL"],                           # Linux 커널 권한 전체 제거
            security_opt=["no-new-privileges:true"],    # 권한 상승 차단
            network_disabled=True,                      # 외부 네트워크 및 AWS IMDS 차단
            mem_limit=lang_config["mem_limit"],
            memswap_limit=lang_config["mem_limit"],
            nano_cpus=lang_config["nano_cpus"],
            pids_limit=lang_config["pids_limit"],
            detach=True,
        )

        result = container.wait(timeout=timeout_sec)
        elapsed_ms = int((time.perf_counter() - start_time) * 1000)
        output = _truncate_output(container.logs(stdout=True, stderr=True))
        return SandboxResult(
            exit_code=int(result.get("StatusCode", -1)),
            output=output,
            elapsed_ms=elapsed_ms,
        )
    except Exception as e:
        elapsed_ms = int((time.perf_counter() - start_time) * 1000)
        if _is_timeout(e):
            raise SandboxTimeoutError(elapsed_ms) from e
        raise SandboxExecutionError(elapsed_ms) from e
    finally:
        if container:
            try:
                container.remove(force=True)
            except Exception:
                # 제거 실패가 작업 결과 기록을 막지 않도록 한다. (기존 동작 유지)
                pass
