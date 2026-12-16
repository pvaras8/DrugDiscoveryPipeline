import errno
import fcntl
import json
import os
from pathlib import Path
import socket
import subprocess
import sys

import pytest

from pipeline.config import ConfigError
from pipeline import run_lock as locking


def test_enolck_does_not_prevent_directory_lock(tmp_path, monkeypatch):
    def unavailable(*args):
        raise OSError(37, os.strerror(errno.ENOLCK))

    monkeypatch.setattr(fcntl, "flock", unavailable)
    with pytest.raises(OSError) as exc:
        fcntl.flock(None)
    assert exc.value.errno == 37

    with locking.run_lock(tmp_path):
        with pytest.raises(ConfigError, match="Experiment locked"):
            with locking.run_lock(tmp_path):
                pytest.fail("A contender entered the locked run")
    assert not (tmp_path / locking.LOCK_DIRECTORY).exists()


def test_lock_excludes_independent_process_and_reports_abandoned_owner(tmp_path):
    process = subprocess.Popen(
        [sys.executable, "-c",
         "import sys; from pathlib import Path; from pipeline.run_lock import run_lock\n"
         "with run_lock(Path(sys.argv[1])):\n"
         "    print('ready', flush=True)\n"
         "    sys.stdin.read()\n", str(tmp_path)],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
    )
    try:
        assert process.stdout.readline().strip() == "ready"
        with pytest.raises(ConfigError, match=f"PID {process.pid} on {socket.gethostname()} since"):
            with locking.run_lock(tmp_path):
                pytest.fail("A second process acquired the lock")
    finally:
        process.kill()
        process.communicate(timeout=10)

    directory = tmp_path / locking.LOCK_DIRECTORY
    assert json.loads((directory / "owner.json").read_text())["pid"] == process.pid
    with pytest.raises(ConfigError, match="Experiment locked"):
        with locking.run_lock(tmp_path):
            pytest.fail("An abandoned lock was reclaimed without operator action")
    directory.rename(tmp_path / "archived")
    with locking.run_lock(tmp_path):
        pass


def test_lock_released_on_exception_with_legacy_lock_file_present(tmp_path):
    legacy = tmp_path / ".workflow.lock"
    legacy.touch()
    with pytest.raises(RuntimeError, match="interrupted"):
        with locking.run_lock(tmp_path):
            raise RuntimeError("interrupted")
    assert legacy.is_file()
    with locking.run_lock(tmp_path):
        pass


def test_resume_identity_accepts_only_the_lock_upgrade(tmp_path):
    workflow = Path("/repo/pipeline/workflow_v2.py")
    old = {"experiment": {"run_id": "original"}, "orchestrator": {"commit": "old"},
           "implementation": {str(workflow): locking._PREVIOUS_WORKFLOW, "/repo/other.py": "same"}}
    current = {**old, "orchestrator": {"commit": "new"}, "implementation": {
        **old["implementation"], str(workflow): locking._COMPATIBLE_WORKFLOW,
        str(Path(locking.__file__).resolve()): "lock-module",
    }}
    manifest = tmp_path / "workflow.json"
    manifest.write_text(json.dumps({"identity": old}))
    assert locking.resume_identity(manifest, current, workflow) == old
    current["implementation"]["/repo/other.py"] = "changed"
    assert locking.resume_identity(manifest, current, workflow) == current
