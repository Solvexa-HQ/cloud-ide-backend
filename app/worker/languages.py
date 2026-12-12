from typing import TypedDict


class LanguageConfig(TypedDict):
    image: str
    mem_limit: str
    nano_cpus: int
    pids_limit: int
    timeout: int
    cmd: list[str]


# 지원 언어별 샌드박스 이미지, 리소스 상한(소형 EC2 최적화) 및 고정 쉘 커맨드
# 보안: 사용자 코드(CODE_B64)와 표준 입력(STDIN_B64)은 컨테이너 환경 변수로만 전달하고,
#       쉘 커맨드에는 사용자 입력을 절대 직접 삽입하지 않는다.
# API의 SUPPORTED_LANGUAGES(app.core.config)와 키 목록이 일치해야 한다.
LANGUAGE_CONFIG: dict[str, LanguageConfig] = {
    "python": {
        "image": "python:3.11-alpine",
        "mem_limit": "128m",
        "nano_cpus": 500_000_000,
        "pids_limit": 32,
        "timeout": 5,
        "cmd": [
            "sh",
            "-c",
            'printf "%s" "$CODE_B64" | base64 -d > /workspace/main.py && '
            'printf "%s" "$STDIN_B64" | base64 -d > /workspace/input.txt && '
            "python3 -I /workspace/main.py < /workspace/input.txt",
        ],
    },
    "java": {
        "image": "ide-jvm-sandbox:latest",
        "mem_limit": "224m",
        "nano_cpus": 1_000_000_000,
        "pids_limit": 64,
        "timeout": 10,
        "cmd": [
            "sh",
            "-c",
            'printf "%s" "$CODE_B64" | base64 -d > /workspace/Main.java && '
            'printf "%s" "$STDIN_B64" | base64 -d > /workspace/input.txt && '
            "javac -J-XX:TieredStopAtLevel=1 -J-Xms32m -J-Xmx112m /workspace/Main.java && "
            "java -XX:TieredStopAtLevel=1 -Xms16m -Xmx64m -cp /workspace Main < /workspace/input.txt",
        ],
    },
    "cpp": {
        "image": "frolvlad/alpine-gxx",
        "mem_limit": "128m",
        "nano_cpus": 500_000_000,
        "pids_limit": 32,
        "timeout": 5,
        "cmd": [
            "sh",
            "-c",
            'printf "%s" "$CODE_B64" | base64 -d > /workspace/main.cpp && '
            'printf "%s" "$STDIN_B64" | base64 -d > /workspace/input.txt && '
            "g++ -O2 /workspace/main.cpp -o /workspace/main && /workspace/main < /workspace/input.txt",
        ],
    },
    "kotlin": {
        "image": "ide-jvm-sandbox:latest",
        "mem_limit": "256m",
        "nano_cpus": 1_000_000_000,
        "pids_limit": 64,
        "timeout": 12,
        "cmd": [
            "sh",
            "-c",
            'printf "%s" "$CODE_B64" | base64 -d > /workspace/Main.kt && '
            'printf "%s" "$STDIN_B64" | base64 -d > /workspace/input.txt && '
            "kotlinc -J-XX:TieredStopAtLevel=1 -J-Xms32m -J-Xmx160m /workspace/Main.kt -d /workspace && "
            "kotlin -J-XX:TieredStopAtLevel=1 -J-Xms16m -J-Xmx64m -classpath /workspace MainKt < /workspace/input.txt",
        ],
    },
}
