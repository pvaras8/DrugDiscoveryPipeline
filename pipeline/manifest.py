"""Atomic run manifest and compatibility helpers."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
from typing import Any


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def stable_hash(value: Any) -> str:
    payload = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()
    return hashlib.sha256(payload).hexdigest()


def atomic_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except Exception:
        if os.path.exists(temporary):
            os.unlink(temporary)
        raise


def git_identity(repository: Path) -> dict[str, Any]:
    def git(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", "-C", str(repository), *args], capture_output=True, text=True, check=False,
        )
    commit = git("rev-parse", "HEAD")
    status = git("status", "--porcelain=v1")
    return {
        "commit": commit.stdout.strip() if commit.returncode == 0 else None,
        "dirty": bool(status.stdout.strip()) if status.returncode == 0 else None,
    }


def verify_outputs(outputs: dict[str, str]) -> bool:
    for filename, expected_hash in outputs.items():
        path = Path(filename)
        if not path.is_file() or sha256_file(path) != expected_hash:
            return False
    return True


class RunManifest:
    def __init__(self, path: Path, identity: dict[str, Any], resume: bool, *, retry_failed: bool = False) -> None:
        self.path = path
        self.retry_failed = retry_failed
        if path.exists():
            if not resume:
                raise RuntimeError(f"Experiment already exists; use --resume: {path.parent}")
            self.data = json.loads(path.read_text(encoding="utf-8"))
            if self.data.get("identity_hash") != stable_hash(identity):
                raise RuntimeError("Resume refused: experiment or infrastructure configuration changed")
        else:
            if resume:
                raise RuntimeError(f"Cannot resume: manifest not found at {path}")
            self.data = {
                "schema_version": 1,
                "identity": identity,
                "identity_hash": stable_hash(identity),
                "created_at": now(),
                "updated_at": now(),
                "status": "running",
                "stages": {},
            }
            self.save()

    def save(self) -> None:
        self.data["updated_at"] = now()
        atomic_json(self.path, self.data)

    def completed(self, stage: str, signature: str) -> bool:
        record = self.data["stages"].get(stage, {})
        return (
            record.get("status") == "completed"
            and record.get("signature") == signature
            and verify_outputs(record.get("output_hashes", {}))
        )

    def start(self, stage: str, signature: str, command: list[str], cwd: Path, log: Path) -> None:
        existing = self.data["stages"].get(stage)
        if existing and existing.get("status") in {"failed", "interrupted"} and stage != "02_original_evaluation" and stage != "05_commercial_evaluation":
            raise RuntimeError(
                f"Safe retry refused for incomplete stage {stage}; use a new run_id to preserve artifacts"
            )
        self.data["stages"][stage] = {
            "status": "running", "signature": signature, "started_at": now(),
            "command": command, "cwd": str(cwd), "log": str(log),
        }
        self.save()

    def finish(self, stage: str, outputs: list[Path], counts: dict[str, int] | None = None) -> None:
        record = self.data["stages"][stage]
        record.update({
            "status": "completed", "completed_at": now(),
            "outputs": [str(path) for path in outputs],
            "output_hashes": {str(path): sha256_file(path) for path in outputs},
            "counts": counts or {},
        })
        self.save()

    def mark(self, stage: str, status: str, reason: str) -> None:
        self.data["stages"][stage] = {
            "status": status, "reason": reason, "completed_at": now(),
        }
        self.save()

    def fail(self, stage: str, error: str) -> None:
        record = self.data["stages"].setdefault(stage, {})
        record.update({"status": "failed", "error": error, "completed_at": now()})
        self.data["status"] = "failed"
        self.save()
