"""Safe subprocess execution and command construction."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import subprocess
import sys
from typing import Any


class StageExecutionError(RuntimeError):
    """Raised when an external scientific stage fails."""


@dataclass(frozen=True)
class CommandSpec:
    stage: str
    argv: list[str]
    cwd: Path
    environment: str | None
    env: dict[str, str]
    log_path: Path

    def display(self) -> str:
        return " ".join(_quote(argument) for argument in self.argv)


def _quote(value: str) -> str:
    if value and all(char.isalnum() or char in "-._/:,=" for char in value):
        return value
    return repr(value)


def python_entrypoint(tool: dict[str, Any]) -> bool:
    kind = tool.get("entrypoint_kind")
    return kind == "script" if kind else str(tool["entrypoint"]).endswith(".py")


def tool_command(tools: dict[str, Any], tool_name: str, arguments: list[str]) -> tuple[list[str], str | None]:
    tool = tools["tools"][tool_name]
    entrypoint = str(tool["entrypoint"])
    executable = tool.get("executable")
    environment = tool.get("environment")
    if executable:
        base = [str(executable)]
    else:
        base = [
            str(tools["execution"].get("conda_executable", "conda")),
            "run", "--no-capture-output", "-n", str(environment),
        ]
        if python_entrypoint(tool):
            base.append("python")
    if python_entrypoint(tool):
        resolved_entrypoint = Path(str(tool["repository"])) / entrypoint
        base.append(str(resolved_entrypoint.resolve()))
    elif not executable:
        base.append(entrypoint)
    return base + arguments, str(environment) if environment else None


def make_spec(
    stage: str,
    tools: dict[str, Any],
    tool_name: str,
    arguments: list[str],
    log_path: Path,
) -> CommandSpec:
    command, environment = tool_command(tools, tool_name, arguments)
    tool = tools["tools"][tool_name]
    scoped_env = {str(key): str(value) for key, value in tool.get("environment_variables", {}).items()}
    return CommandSpec(
        stage=stage,
        argv=command,
        cwd=Path(str(tool["repository"])),
        environment=environment,
        env=scoped_env,
        log_path=log_path,
    )


class Executor:
    def __init__(self, dry_run: bool = False) -> None:
        self.dry_run = dry_run

    def run(self, spec: CommandSpec) -> None:
        print(f"[{spec.stage}] cwd={spec.cwd}")
        print(f"[{spec.stage}] environment={spec.environment or 'direct executable'}")
        print(f"[{spec.stage}] command={spec.display()}")
        print(f"[{spec.stage}] log={spec.log_path}")
        if self.dry_run:
            return
        spec.log_path.parent.mkdir(parents=True, exist_ok=True)
        environment = os.environ.copy()
        environment.update(spec.env)
        with spec.log_path.open("a", encoding="utf-8") as log:
            log.write(f"COMMAND: {spec.display()}\nCWD: {spec.cwd}\n")
            completed = subprocess.run(
                spec.argv,
                cwd=spec.cwd,
                env=environment,
                stdout=log,
                stderr=subprocess.STDOUT,
                text=True,
                check=False,
            )
        if completed.returncode != 0:
            raise StageExecutionError(
                f"Stage {spec.stage} failed with exit code {completed.returncode}; see {spec.log_path}"
            )


def environment_available(tools: dict[str, Any], tool_name: str) -> tuple[bool, str]:
    tool = tools["tools"][tool_name]
    if tool.get("executable"):
        executable = Path(str(tool["executable"]))
        return executable.is_file(), str(executable)
    conda = str(tools["execution"].get("conda_executable", "conda"))
    environment = str(tool["environment"])
    try:
        completed = subprocess.run(
            [conda, "run", "--no-capture-output", "-n", environment, "python", "--version"],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError as exc:
        return False, str(exc)
    detail = (completed.stdout or completed.stderr).strip()
    if completed.returncode != 0:
        return False, detail
    entrypoint = str(tool["entrypoint"])
    if not python_entrypoint(tool):
        probe = subprocess.run(
            [
                conda, "run", "--no-capture-output", "-n", environment,
                "python", "-c",
                "import shutil,sys;sys.exit(0 if shutil.which(sys.argv[1]) else 1)",
                entrypoint,
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if probe.returncode != 0:
            return False, f"entry point not found in environment: {entrypoint}"
    return True, detail


def named_environment_available(tools: dict[str, Any], environment: str) -> tuple[bool, str]:
    conda = str(tools["execution"].get("conda_executable", "conda"))
    try:
        completed = subprocess.run(
            [conda, "run", "--no-capture-output", "-n", environment, "python", "--version"],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError as exc:
        return False, str(exc)
    return completed.returncode == 0, (completed.stdout or completed.stderr).strip()
