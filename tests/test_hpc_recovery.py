"""Regression tests for scoped import checks and explicit stage recovery."""

import json
import os
from pathlib import Path
import sys

import pytest

from pipeline.config import ConfigError
from pipeline.config_v2 import load_v2
from pipeline.execution import Executor, StageExecutionError, check_imports, make_spec
from pipeline.retry import archive_attempt
from pipeline.workflow_v2 import execute
from test_pipeline_v2 import ROOT, experiment, fake_screening, project, run


def test_pock_path_in_child_preserves_both_sources_and_isolates_other_tools(tmp_path, monkeypatch):
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts/echo.py").write_text("import os; print(os.environ.get('PYTHONPATH'))")
    base = {"repository": str(tmp_path), "executable": sys.executable, "entrypoint": "scripts/echo.py"}
    tools = {"tools": {"pockliggpt_generate": {**base, "environment_variables": {"PYTHONPATH": "/tool"}},
                       "molecular_filters": base}}
    monkeypatch.setenv("PYTHONPATH", "/inherited")
    for name in tools["tools"]:
        Executor().run(make_spec(name, tools, name, [], tmp_path / f"{name}.log"))
    assert (tmp_path / "pockliggpt_generate.log").read_text().splitlines()[-1].split(os.pathsep) == [
        str(tmp_path), "/tool", "/inherited"]
    assert (tmp_path / "molecular_filters.log").read_text().splitlines()[-1] == "/inherited"
    assert os.environ["PYTHONPATH"] == "/inherited"


@pytest.mark.parametrize("partial", [False, True])
def test_retry_archives_generate_and_reuses_completed_filter(fake_screening, partial):
    root, target, protocol, tools, pock = fake_screening
    target["pockliggpt"] = {
        "compatible_target": target["id"], "reward_metadata": str(pock / "rewards.csv"),
        "pocket_str_path": str(pock / "pocket.txt"), "pocket_emb_path": str(pock / "pocket.npy"),
        "base_checkpoint": str(pock / "base.pt"),
    }
    script = pock / "generate.py"
    original = script.read_text()
    script.write_text(
        "from pathlib import Path\nimport sys\n"
        "if Path('fail-once').exists():\n"
        "    Path('fail-once').unlink()\n"
        f"    if {partial}:\n"
        "        out = Path(sys.argv[sys.argv.index('--output-dir') + 1]); out.mkdir()\n"
        "        (out / 'partial.csv').write_text('preserve me')\n"
        "    sys.exit('test failure')\n" + original
    )
    (pock / "fail-once").touch()
    path = experiment(root, ["physchem", "generate"], tools, target=target, protocol=protocol,
                      inputs={"molecules_csv": "molecules.csv"})
    config = load_v2(path)
    with pytest.raises(StageExecutionError):
        execute(config, dry_run=False, preflight=False, resume=False)
    initial = json.loads((config.root / "workflow.json").read_text())
    with pytest.raises(ConfigError, match="Incomplete stage generate"):
        execute(config, dry_run=False, preflight=False, resume=True)
    from dataclasses import replace
    changed = replace(config, experiment={**config.experiment, "generation": {"total_molecules": 3}})
    with pytest.raises(ConfigError, match="scientific configuration changed"):
        execute(changed, dry_run=False, preflight=False, resume=True, retry_failed=True)
    (pock / "seed.csv").write_text("changed seed")
    with pytest.raises(ConfigError, match="Inputs changed"):
        execute(config, dry_run=False, preflight=False, resume=True, retry_failed=True)
    (pock / "seed.csv").write_text("test data")
    execute(config, dry_run=False, preflight=False, resume=True, retry_failed=True)
    final = json.loads((config.root / "workflow.json").read_text())
    assert final["stages"]["physchem"] == initial["stages"]["physchem"]
    generation = final["stages"]["generate"]
    attempt, = generation["attempt_history"]
    assert generation["status"] == "completed" and generation["attempts"] == 2
    assert attempt["classification"] == ("partial" if partial else "no_results")
    archive = Path(attempt["archive"]) / "artifacts"
    assert "test failure" in (archive / "logs/generate.log").read_text()
    if partial:
        assert (archive / "00_generation/partial.csv").read_text() == "preserve me"


def test_preflight_catches_missing_import_without_running_entrypoint(fake_screening):
    root, target, protocol, tools, pock = fake_screening
    package = pock / "pockliggpt"
    package.mkdir()
    (package / "__init__.py").write_text("")
    module = package / "generation.py"
    module.write_text("import deliberate_missing_pockliggpt_test_dependency")
    target["pockliggpt"] = {
        "compatible_target": target["id"], "reward_metadata": str(pock / "rewards.csv"),
        "pocket_str_path": str(pock / "pocket.txt"), "pocket_emb_path": str(pock / "pocket.npy"),
        "base_checkpoint": str(pock / "base.pt"),
    }
    path = experiment(root, ["generate"], tools, target=target, protocol=protocol)
    assert run(path, "--dry-run").returncode == 0
    failed = run(path, "--preflight")
    assert failed.returncode == 1 and "deliberate_missing_pockliggpt_test_dependency" in failed.stderr
    module.write_text("import os, pathlib\n"
                      "assert str(pathlib.Path.cwd()) == os.environ['PYTHONPATH'].split(os.pathsep)[0]\n"
                      "allocate_budget = load_checkpoints = select_checkpoints = lambda: None\n")
    check_imports(tools, "pockliggpt_generate")
    assert run(path, "--preflight").returncode == 0
    assert not (root / "runs").exists()


def test_archive_keeps_native_checkpoints_and_dependent_pose_paths(tmp_path):
    native = tmp_path / "dock"
    for directory in (".checkpoints", "output", "vina_results", "logs"):
        (native / directory).mkdir(parents=True)
    checkpoint = native / ".checkpoints/experiment_manifest.json"
    checkpoint.write_text("{}")
    pose = native / "vina_results/pose.pdbqt"
    pose.write_text("pose")
    partial = native / "output/partial.csv"
    partial.write_text("partial")
    attempt = archive_attempt(tmp_path, "dock", {"status": "running"}, [native], native_run=native)
    archive = Path(attempt["archive"])
    assert attempt["classification"] == "interrupted" and attempt["checkpoint_retained"]
    assert checkpoint.is_file() and pose.is_file() and not partial.exists()
    assert (archive / "native_checkpoints/experiment_manifest.json").is_file()
    assert (archive / "artifacts/dock/output/partial.csv").read_text() == "partial"


def test_retry_dock_reuses_compatible_native_checkpoint(fake_screening):
    root, target, protocol, tools, _ = fake_screening
    drug = Path(tools["tools"]["drug_repurposing"]["repository"])
    script = drug / "run_docking.py"
    original = script.read_text()
    script.write_text(
        "from pathlib import Path\nimport sys\n"
        "root=Path(sys.argv[sys.argv.index('--runs-root')+1])/'dock'\n"
        "output=root/'output'\n"
        "if not (root/'.checkpoints/experiment_manifest.json').exists():\n"
        "    (root/'.checkpoints').mkdir(parents=True)\n"
        "    (root/'.checkpoints/experiment_manifest.json').write_text('{}')\n"
        "    output.mkdir(); (output/'partial.csv').write_text('partial')\n"
        "    sys.exit('checkpoint saved')\n"
        "assert not (output/'partial.csv').exists()\n" + original
    )
    config = load_v2(experiment(root, ["dock"], tools, target=target, protocol=protocol,
                                inputs={"molecules_csv": "molecules.csv"}))
    with pytest.raises(StageExecutionError):
        execute(config, dry_run=False, preflight=False, resume=False)
    execute(config, dry_run=False, preflight=False, resume=True, retry_failed=True)
    stage = json.loads((config.root / "workflow.json").read_text())["stages"]["dock"]
    assert stage["attempts"] == 2 and stage["attempt_history"][0]["checkpoint_retained"]
    assert (config.root / "dock/output/vina_results.csv").is_file()


def test_upgrade_only_accepts_verified_implementation_hashes(tmp_path):
    from pipeline.manifest import sha256_file, stable_hash
    from pipeline.retry import _COMPATIBLE_UPDATE, upgrade_retry_identity

    old_files = {str(ROOT / name): hashes[0] for name, hashes in _COMPATIBLE_UPDATE.items()}
    # The allowlist describes a historical audited upgrade, not the current checkout.
    new_files = {str(ROOT / name): hashes[1] for name, hashes in _COMPATIBLE_UPDATE.items()}
    retry_module = ROOT / "pipeline/retry.py"
    new_files[str(retry_module)] = sha256_file(retry_module)
    old = {"implementation": old_files, "orchestrator": {"commit": "df777f6"}, "protocol": {}}
    new = {**old, "implementation": new_files, "orchestrator": {"commit": "updated"}}
    path = tmp_path / "workflow.json"
    path.write_text(json.dumps({"identity": old, "identity_hash": stable_hash(old)}))
    assert upgrade_retry_identity(path, new, ROOT) == old
    modified = {**new, "implementation": {**new_files, str(ROOT / "run_pipeline.py"): "changed"}}
    assert upgrade_retry_identity(path, modified, ROOT) == modified
    current_files = {name: sha256_file(Path(name)) for name in new_files}
    current = {**new, "implementation": current_files}
    if current_files != new_files:
        assert upgrade_retry_identity(path, current, ROOT) == current
