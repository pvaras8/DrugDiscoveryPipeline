"""Archive failed attempts while keeping verified artifacts and native checkpoints."""

import json
from pathlib import Path
import shutil
import tempfile

from pipeline.config import ConfigError
from pipeline.manifest import atomic_json, now, stable_hash


def archive_attempt(root: Path, stage: str, record: dict, paths: list[Path], *,
                    native_run: Path | None = None) -> dict:
    parent = root / "attempts" / stage
    parent.mkdir(parents=True, exist_ok=True)
    archive = Path(tempfile.mkdtemp(prefix="attempt-", dir=parent))
    checkpoint = native_run / ".checkpoints" if native_run else None
    if checkpoint and (checkpoint / "experiment_manifest.json").is_file():
        # Keep the working checkpoint and any referenced poses/predictions.
        # The native runner validates its identity again before using it.
        for path in checkpoint.glob("*.json"):
            try:
                if not isinstance(json.loads(path.read_text()), dict):
                    raise ValueError("expected a JSON object")
            except (OSError, ValueError) as exc:
                raise ConfigError(f"Native checkpoint is corrupt or unreadable: {path}") from exc
        shutil.copytree(checkpoint, archive / "native_checkpoints")
        paths = [path for path in paths if path != native_run]
        paths.extend((native_run / "output", native_run / "logs"))
    elif native_run and native_run not in paths:
        paths.append(native_run)

    existing = [path for path in dict.fromkeys(paths) if path.exists() or path.is_symlink()]
    has_results = any(path.suffix != ".log" and path.name != "logs" for path in existing) or (archive / "native_checkpoints").is_dir()
    interrupted = record.get("status") in {"running", "interrupted"}
    attempt = {"archived_at": now(), "record": {key: value for key, value in record.items()
                                                if key != "attempt_history"},
               "artifacts": [str(path.relative_to(root)) for path in existing],
               "checkpoint_retained": (archive / "native_checkpoints").is_dir(),
               "classification": "interrupted" if interrupted else "partial" if has_results else "no_results",
               "archive": str(archive)}
    atomic_json(archive / "attempt.json", attempt)
    for path in existing:
        target = archive / "artifacts" / path.relative_to(root)
        target.parent.mkdir(parents=True, exist_ok=True)
        path.rename(target)
    return attempt


def check_retry_order(stages: list, records: dict) -> None:
    incomplete = False
    for stage in stages:
        status = records.get(stage.name, {}).get("status")
        if status in {"failed", "interrupted", "running"}:
            incomplete = True
        elif status == "completed" and incomplete:
            raise ConfigError(f"Completed downstream stage {stage.name} follows an incomplete stage; use a new run_id")


def validate_retry_identity(path: Path, current: dict) -> None:
    data = json.loads(path.read_text())
    previous = data.get("identity", {})
    if stable_hash(previous) != data.get("identity_hash"):
        raise ConfigError("Workflow manifest identity is corrupt; recover it before retrying")
    if previous == current:
        return
    if any(previous.get(key) != current.get(key) for key in ("experiment", "target", "protocol")):
        raise ConfigError("Experiment or scientific configuration changed; use a new run_id")
    if previous.get("tools") != current.get("tools"):
        raise ConfigError("Infrastructure configuration changed; use a new run_id")
    raise ConfigError("Orchestrator version or implementation changed; use a new run_id")


def upgrade_retry_identity(path: Path, current: dict, repository: Path) -> dict:
    """Allow the audited integration-only upgrade across an existing manifest."""
    previous = json.loads(path.read_text()).get("identity", {})
    old_files = previous.get("implementation", {})
    new_files = current["implementation"]
    if old_files == new_files:
        return current
    replacements = {}
    for relative, hashes in _COMPATIBLE_UPDATE.items():
        name = str(repository / relative)
        before, after = hashes
        if old_files.get(name) != before or new_files.get(name) != after:
            return current
        replacements[name] = after
    retry_module = str(Path(__file__).resolve())
    if retry_module in old_files or new_files != {
        **old_files, **replacements, retry_module: new_files[retry_module]
    }:
        return current
    expected = {**previous, "implementation": new_files, "orchestrator": current["orchestrator"]}
    return previous if expected == current else current


# Reviewed upgrade from df777f6. Other changes keep the strict manifest check.
_COMPATIBLE_UPDATE = {
    'run_pipeline.py': (
        'bb7a9fcecf2ce020fe0da4dd3a7d104ef7373bc44f96d98eeb9e2a49135ca045',
        'a367fe5a90a476d1f46b2b4c2f5125ea34cf503d848a8bd1cf6bccca6bfe4ea3',
    ),
    'pipeline/execution.py': (
        '2baadcefa9542bfd4b0894348a4a3ce95b19fddd1ca814eb37a29c282422a7f8',
        '0633de7cd9bbb47802a3e2e2fa0d073e1b060f46d2b4247e5d0857826fb7834d',
    ),
    'pipeline/manifest.py': (
        '0d25fc06248d9349349dde299d5b657c0b98bb185203513e2af3f74c2b0ba6a6',
        '002c63f28e1c262a0c67be6f3c2f7a5603f9cf76e050242e6ea938cd6401d716',
    ),
    'pipeline/workflow_v2.py': (
        '1bedaf137d7763e5d6aa199b6aa1f9a9d1ee198966b26dd6529fed2ac00a4417',
        '21431fe7714abc1f3792d3a5af28d4295e055fb1afcd913bebc246ac03a39620',
    ),
}
