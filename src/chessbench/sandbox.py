"""Legacy generated-code containment. V1 never executes submitted code."""

from pathlib import Path
import re
import shutil


def legacy_container_command(image: str, workspace: Path, source: Path, budget_env: dict, *, name="chessbench-legacy") -> list[str]:
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", image):
        raise ValueError("legacy sandbox requires an immutable local Docker image ID (sha256:...)")
    if shutil.which("docker") is None:
        raise RuntimeError("Docker is required for legacy generated-code evaluation")
    if not re.fullmatch(r"chessbench-[a-zA-Z0-9_-]+", name):
        raise ValueError("invalid sandbox container name")
    command = ["docker", "run", "--rm", "--name", name, "--network=none", "--read-only",
               "--cap-drop=ALL", "--security-opt=no-new-privileges", "--pids-limit=32",
               "--memory=256m", "--cpus=1", "--user=65534:65534", "--interactive",
               "--tmpfs=/tmp:rw,noexec,nosuid,size=16m", "--workdir=/policy",
               "--mount", f"type=bind,source={workspace.resolve()},target=/policy,readonly",
               "--mount", f"type=bind,source={source.resolve()},target=/runtime,readonly",
               "--env", "PYTHONPATH=/runtime", "--env", "PYTHONDONTWRITEBYTECODE=1"]
    for key in ("CHESSBENCH_EFFORT_BUDGET", "CHESSBENCH_EVAL_BUDGET"):
        if key in budget_env:
            command += ["--env", f"{key}={int(budget_env[key])}"]
    return command + [image, "python3", "_bot_host.py"]
