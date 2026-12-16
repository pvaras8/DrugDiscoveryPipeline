"""Filesystem lock for v2 runs sharing an output directory."""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import socket

from pipeline.config import ConfigError
from pipeline.manifest import atomic_json, now

LOCK_DIRECTORY = ".workflow.lock.d"

# Only the published pre-lock-change implementation can cross this upgrade.
_PREVIOUS_WORKFLOW = "84c4bf9ce06006bcd0f7d28265f37cfc879045230e47c302bee2078dae11915d"
_COMPATIBLE_WORKFLOW = "1bedaf137d7763e5d6aa199b6aa1f9a9d1ee198966b26dd6529fed2ac00a4417"


@contextmanager
def run_lock(root: Path):
    root.mkdir(parents=True, exist_ok=True)
    lock = root / LOCK_DIRECTORY
    owner = lock / "owner.json"
    try:
        # The shared filesystem arbitrates mkdir, independently of flock/NLM.
        lock.mkdir()
    except FileExistsError as exc:
        try:
            recorded = json.loads(owner.read_text())
            detail = f"PID {recorded['pid']} on {recorded['hostname']} since {recorded['created_at']}"
        except (OSError, ValueError, TypeError, KeyError):
            detail = "owner metadata unavailable"
        raise ConfigError(
            f"Experiment locked at {lock} ({detail}). "
            "If abandoned, verify the job and its workers have stopped before moving the lock directory."
        ) from exc
    try:
        atomic_json(owner, {"pid": os.getpid(), "hostname": socket.gethostname(), "created_at": now()})
        yield
    finally:
        owner.unlink(missing_ok=True)
        lock.rmdir()


def resume_identity(manifest_path: Path, current: dict, workflow_path: Path) -> dict:
    """Preserve the recorded identity for the lock-only upgrade."""
    manifest = json.loads(manifest_path.read_text())
    previous = manifest.get("identity", {})
    old_files = previous.get("implementation", {})
    new_files = current["implementation"]
    workflow = str(workflow_path)
    if old_files.get(workflow) != _PREVIOUS_WORKFLOW or new_files.get(workflow) != _COMPATIBLE_WORKFLOW:
        return current

    baseline_files = {**old_files, workflow: _COMPATIBLE_WORKFLOW}
    baseline_files[str(Path(__file__).resolve())] = new_files[str(Path(__file__).resolve())]
    if new_files != baseline_files:
        return current
    expected = {**previous, "implementation": new_files, "orchestrator": current["orchestrator"]}
    return previous if expected == current else current
