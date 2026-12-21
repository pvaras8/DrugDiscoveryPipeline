"""v2 contract tests. Mock subprocesses are labelled; native tests use local checkouts."""

from __future__ import annotations

import csv
import json
from pathlib import Path
import subprocess
import sys

import pytest
import yaml

from pipeline.config import ConfigError
from pipeline.config_v2 import load_v2
from pipeline.workflow_v2 import execute, plan, vina_settings
from test_pipeline_v1 import ROOT, project, write_csv  # Reuse the native CLI doubles.

SAMPLE = ROOT / "configs/examples/dyrk1a_smoke.csv"
DRUG_REPO = ROOT.parent / "drug-repurposing"
FILTER_REPO = ROOT.parent / "MolecularFilters"
COMMERCIAL_REPO = ROOT.parent / "CommercialAnalogSearch"


def dump(path: Path, data: dict) -> Path:
    path.write_text(yaml.safe_dump(data))
    return path


def tool(repository: Path, entrypoint: str) -> dict:
    return {"repository": str(repository), "entrypoint": entrypoint, "executable": sys.executable}


def experiment(tmp_path, steps, tools, *, target=None, protocol=None, inputs=None):
    dump(tmp_path / "infrastructure.yaml", tools)
    dump(tmp_path / "protocol.yaml", protocol or {})
    data = {
        "schema_version": 2, "run_id": "run", "infrastructure": "infrastructure.yaml",
        "protocol": "protocol.yaml", "output_root": "runs", "steps": steps, "inputs": inputs or {},
    }
    if target:
        dump(tmp_path / "target.yaml", target)
        data["target"] = "target.yaml"
    return dump(tmp_path / "v2.yaml", data)


def run(config: Path, *flags: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(ROOT / "run_pipeline.py"), "--config", str(config), *flags],
        cwd=config.parent, capture_output=True, text=True,
    )


@pytest.mark.parametrize("name", sorted(p.name for p in (ROOT / "configs/experiments").glob("*.yaml")))
def test_shipped_examples_dry_run(name, tmp_path):
    result = run(ROOT / "configs/experiments" / name, "--dry-run", "--runs-root", str(tmp_path / "untouched"))
    assert result.returncode == 0, result.stderr
    assert not (tmp_path / "untouched").exists()


def test_override_and_paths_resolve_from_declaring_file(tmp_path):
    exp = experiment(tmp_path, ["analog_search"], {},
                     protocol={"commercial_search": {"top_k": 20, "mode": "topk"}},
                     inputs={"molecules_csv": "source.csv"})
    data = yaml.safe_load(exp.read_text())
    data["overrides"] = {"commercial_search": {"top_k": 3}}
    dump(exp, data)
    loaded = load_v2(exp)
    assert loaded.protocol["commercial_search"] == {"top_k": 3, "mode": "topk"}
    assert yaml.safe_load((tmp_path / "protocol.yaml").read_text())["commercial_search"]["top_k"] == 20
    assert plan(loaded)[0].source == tmp_path / "source.csv"
    data["overrides"] = {"commercial_search": {"topkk": 3}}
    dump(exp, data)
    with pytest.raises(ConfigError, match=r"experiment.overrides.commercial_search.topkk"):
        load_v2(exp)


def test_dependency_probe_only_for_requested_tools(tmp_path):
    conf = experiment(tmp_path, ["admet_ai"], {"tools": {"molecular_filters": {"repository": "/missing"}}},
                      inputs={"molecules_csv": str(SAMPLE)})
    result = run(conf, "--preflight")
    assert result.returncode == 1
    assert "tools.admet_ai" in result.stderr
    assert "tools.molecular_filters" not in result.stderr


def test_svr_target_guard_and_missing_model_do_not_fall_back(tmp_path):
    native = tmp_path / "vina.json"
    native.write_text(json.dumps({"affinity": {
        "enabled": True, "model": "svr_fp_pose",
        "project_dir": str(tmp_path), "script": "predict.py",
    }}))
    (tmp_path / "predict.py").touch()
    conf = experiment(tmp_path, ["svr"], {}, target={"id": "new_target"},
                      protocol={"screening": {"vina_config": "vina.json", "svr_targets": ["dyrk1a_6eif"]}},
                      inputs={"vina_results_csv": "poses.csv", "poses_target": "new_target"})
    loaded = load_v2(conf)
    with pytest.raises(ConfigError, match="not registered"):
        vina_settings(loaded, plan(loaded)[0])
    dump(tmp_path / "protocol.yaml", {"screening": {"vina_config": "vina.json", "svr_scope": "general"}})
    loaded = load_v2(conf)
    with pytest.raises(ConfigError, match="Missing svr_model"):
        vina_settings(loaded, plan(loaded)[0])


@pytest.fixture
def fake_screening(project, monkeypatch):
    tools = yaml.safe_load(project["tools"].read_text())
    del tools["tools"]["pockliggpt_train"]
    root = project["root"]
    # Reuse the existing CLI doubles. Run receptor validation against the real repo in other tests.
    monkeypatch.setattr("pipeline.workflow_v2.target_command", lambda config, run_root, *args, **kw: fake_target_spec(run_root))
    filter_repo = Path(tools["tools"]["molecular_filters"]["repository"])
    dump(filter_repo / "config.yaml", {
        "filters": {"toxicity": True, "chemist": True},
        "models": {"toxicity": "models/epoch=19-step=1960-2.ckpt", "chemist": "models/chemist_filter_v2.joblib"},
        "thresholds": {},
    })
    for name in ("epoch=19-step=1960-2.ckpt", "chemist_filter_v2.joblib"):
        (filter_repo / "models").mkdir(exist_ok=True)
        (filter_repo / "models" / name).touch()
    pock_repo = Path(tools["tools"]["pockliggpt_generate"]["repository"])
    for filename in ("seed.csv", "meta.pkl", "base.pt", "ppo.pt", "pocket.txt", "pocket.npy"):
        (pock_repo / filename).write_text("test data")
    (pock_repo / "rewards.csv").write_text("epoch,reward,checkpoint_path\n1,0.5,ppo.pt\n")
    dump(root / "inference.yaml", {"tokenizer": {"meta_path": "meta.pkl"}, "data": {"seed_smiles_csv": "seed.csv"}})
    (root / "vina.json").write_text('{"run_vina":true,"affinity":{"enabled":false}}')
    tools["tools"]["boltz2"] = tool(root, "fake_boltz.py")
    (root / "fake_boltz.py").write_text('''
import sys
from pathlib import Path
out=Path(sys.argv[sys.argv.index("--runs-root")+1])/"boltz2/output"
out.mkdir(parents=True)
(out/"boltz_only_results.csv").write_text("molecule_id,smiles,boltz_status\\nq1,CCO,completed\\n")
(out/"template_validation.json").write_text("{}")
''')
    target = {"id": "new_protein", "chain": "A", "receptor_pdbqt": "receptor.pdbqt",
              "pocket": {"center": [1, 2, 3], "size": [20, 20, 20]}}
    protocol = {"screening": {"vina_config": "vina.json", "run_boltz": False},
                "docking": {"native_config": "vina.json"}, "boltz": {"msa_mode": "empty"},
                "generation": {"inference_config": "inference.yaml"}}
    return root, target, protocol, tools, pock_repo


def fake_target_spec(root):
    from pipeline.execution import CommandSpec

    return CommandSpec("validate_target", [
        sys.executable, "-c",
        "from pathlib import Path; import sys; p=Path(sys.argv[1]); "
        "(p/'validation.json').write_text('{}'); (p/'affinity.yaml').write_text('{}')",
        str(root / "target"),
    ], root, None, {}, root / "logs/target.log")


def test_mock_screening_external_lowercase_csv_without_ppo(fake_screening):
    root, target, protocol, tools, _ = fake_screening
    source = root / "external.csv"
    write_csv(source, [{"molecule_id": "q1", "smiles": "CCO", "drugbank_id": "DB1"}])
    del tools["tools"]["pockliggpt_generate"]
    del tools["tools"]["boltz2"]
    conf = load_v2(experiment(root, ["screening"], tools, target=target, protocol=protocol,
                              inputs={"molecules_csv": "external.csv"}))
    execute(conf, dry_run=False, preflight=False, resume=False)
    assert "drugbank_id" in (conf.root / "final/candidates_for_chemist.csv").read_text()
    native = json.loads((conf.root / "manifest.json").read_text())
    argv = native["stages"]["02_original_evaluation"]["command"]
    assert "--pocket-center=1,2,3" in argv and "--run-boltz" not in argv


def test_mock_campaign_waits_and_resumes_without_generation_or_screening(fake_screening):
    root, target, protocol, tools, pock_repo = fake_screening
    target["pockliggpt"] = {key: str(pock_repo / path) for key, path in (
        ("base_checkpoint", "base.pt"), ("pocket_str_path", "pocket.txt"),
        ("pocket_emb_path", "pocket.npy"), ("reward_metadata", "rewards.csv"),
    )}
    target["pockliggpt"]["compatible_target"] = target["id"]
    config = load_v2(experiment(root, ["generate", "screening", "commercial_followup"], tools,
                                target=target, protocol=protocol, inputs={"approval_csv": "approved.csv"}))
    execute(config, dry_run=False, preflight=False, resume=False)
    state = config.root / "workflow.json"
    first = json.loads(state.read_text())
    assert first["status"] == "awaiting_chemist_review"
    assert "commercial_followup" not in first["stages"]
    assert "PG-1" in (config.root / "final/candidates_for_chemist.csv").read_text()
    (pock_repo / "generate.py").unlink()
    write_csv(root / "approved.csv", [{"molecule_id": "PG-1", "approved": "true"}])
    execute(config, dry_run=False, preflight=False, resume=True)
    second = json.loads(state.read_text())
    for stage in ("generate", "screening"):
        assert first["stages"][stage] == second["stages"][stage]
    assert second["status"] == "completed"
    lineage = (config.root / "final/final_commercial_lineage.csv").read_text()
    assert "PG-1" in lineage and "CAS-0000001" in lineage and "original__checkpoint_provenance" in lineage
    write_csv(root / "approved.csv", [{"molecule_id": "PG-1", "approved": "false"}])
    with pytest.raises(ConfigError, match="Recorded input changed for commercial_followup"):
        execute(config, dry_run=False, preflight=False, resume=True)


def test_mock_docking_and_direct_boltz_launch(fake_screening):
    root, target, protocol, tools, _ = fake_screening
    config = load_v2(experiment(root, ["dock", "boltz2"], tools, target=target, protocol=protocol,
                                inputs={"molecules_csv": "molecules.csv"}))
    execute(config, dry_run=False, preflight=False, resume=False)
    assert (config.root / "dock/output/vina_results.csv").is_file()
    assert (config.root / "boltz2/output/boltz_only_results.csv").is_file()


def test_mock_admet_output_is_registered(tmp_path):
    script = tmp_path / "admet_stub.py"
    script.write_text('''
from pathlib import Path
import sys
folder=Path(sys.argv[sys.argv.index("--output-dir")+1])/"mock_run"
folder.mkdir(parents=True)
for name in ("predictions.csv", "predictions_admet_only.csv", "invalid_smiles.csv", "summary.json"):
    (folder/name).write_text("mock")
''')
    config = load_v2(experiment(tmp_path, ["admet_ai"], {"tools": {"admet_ai": tool(tmp_path, script.name)}},
                                inputs={"molecules_csv": str(SAMPLE)}))
    execute(config, dry_run=False, preflight=False, resume=False)
    data = json.loads((config.root / "workflow.json").read_text())
    assert len(data["stages"]["admet_ai"]["outputs"]) == 4


def test_native_ranking_and_v2_export_are_equivalent(tmp_path):
    if not (DRUG_REPO / "run_docking.py").is_file():
        pytest.skip("native drug-repurposing sibling required")
    source = tmp_path / "scores.csv"
    write_csv(source, [{"molecule_id": identifier, "status": "completed", "smiles": "CCO",
                        "boltz_status": "completed", "boltz_affinity_pred_value": "-1",
                        "boltz_affinity_probability_binary": score}
                       for identifier, score in (("passing", "0.7"), ("rejected", "0.1"))])
    conf = experiment(tmp_path, ["rank"], {"tools": {"drug_repurposing": tool(DRUG_REPO, "run_docking.py")}},
                      inputs={"evaluation_csv": "scores.csv"})
    result = run(conf)
    assert result.returncode == 0, result.stderr
    expected = tmp_path / "native.csv"
    native = (
        "import csv,sys; from pathlib import Path;"
        "from repurposing_pipeline.ranking import apply_ranking;"
        "from repurposing_pipeline.io import write_selected_candidates;"
        "write_selected_candidates(apply_ranking(list(csv.DictReader(open(sys.argv[1])))),Path(sys.argv[2]))"
    )
    subprocess.run([sys.executable, "-c", native, str(source), str(expected)], cwd=tmp_path, check=True,
                   env={**__import__("os").environ, "PYTHONPATH": str(DRUG_REPO / "src")})
    assert (tmp_path / "runs/run/rank/selected_candidates.csv").read_bytes() == expected.read_bytes()


def test_native_boltz_preflight_builds_pdb_only_target_without_ppo(tmp_path):
    receptor = DRUG_REPO / "pdbs/6eif_receptor_prepared.pdbqt"
    if not receptor.is_file():
        pytest.skip("prepared 6EIF in native sibling required")
    original = tmp_path / "new_target.pdb"
    original.write_text("\n".join(line[:66] for line in receptor.read_text().splitlines() if line.startswith("ATOM")) + "\nEND\n")
    target = {"id": "pdb_only", "chain": "A", "receptor_pdb": "new_target.pdb",
              "pocket": {"center": [7.8, 17.01, -47.09], "size": [20, 20, 20]}}
    conf = experiment(tmp_path, ["boltz2"], {"tools": {"boltz2": tool(DRUG_REPO, "run_boltz_only.py")}},
                      target=target, inputs={"molecules_csv": str(SAMPLE)}, protocol={"boltz": {"msa_mode": "empty"}})
    result = run(conf, "--preflight")
    assert result.returncode == 0, result.stderr
    assert "preflight_ok" in result.stdout and not (tmp_path / "runs").exists()
    target["chain"] = "B"
    dump(tmp_path / "target.yaml", target)
    result = run(conf, "--preflight")
    assert result.returncode == 1
    assert "Chain B missing" in result.stderr


@pytest.mark.parametrize("stage", ["physchem", "tox21"])
def test_real_molecular_filters_matches_native_cli(tmp_path, stage):
    import importlib.util

    if not (FILTER_REPO / "run_filters.py").is_file() or importlib.util.find_spec("rdkit") is None:
        pytest.skip("native MolecularFilters and RDKit required")
    if stage == "tox21" and importlib.util.find_spec("chemprop") is None:
        pytest.skip("native Chemprop model environment required")
    config = experiment(tmp_path, [stage], {"tools": {"molecular_filters": tool(FILTER_REPO, "run_filters.py")}},
                        inputs={"molecules_csv": str(SAMPLE)})
    result = run(config)
    assert result.returncode == 0, result.stderr + "\n" + (
        tmp_path / f"runs/run/logs/{stage}.log"
    ).read_text()
    root = tmp_path / "runs/run"
    expected = tmp_path / "native/accepted.csv"
    subprocess.run([sys.executable, str(FILTER_REPO / "run_filters.py"), "--input-csv", str(SAMPLE),
                    "--output-csv", str(expected), "--config", str(root / f"effective/{stage}.yaml")],
                   capture_output=True, check=True)
    for name in ("accepted.csv", "accepted_rejected.csv", "accepted_summary.csv"):
        assert (expected.parent / name).read_bytes() == (root / stage / name).read_bytes()


def test_real_enamine_compare_matches_native_cli(tmp_path):
    cli = COMMERCIAL_REPO / ".venv/bin/commercial-search"
    index = COMMERCIAL_REPO / "indices"
    if not cli.is_file() or not (index / "enamine/metadata.json").is_file():
        pytest.skip("local test Enamine index and installed CLI required")
    config = experiment(tmp_path, ["analog_search"], {
        "tools": {"commercial_search": {"repository": str(COMMERCIAL_REPO), "executable": str(cli),
                                        "entrypoint": "commercial-search"}},
        "paths": {"commercial_index_root": str(index)},
    }, protocol={"commercial_search": {"top_k": 2}}, inputs={"molecules_csv": str(SAMPLE)})
    result = run(config)
    assert result.returncode == 0, result.stderr
    output = tmp_path / "native"
    subprocess.run([str(cli), "compare", "--input", str(SAMPLE), "--index-root", str(index),
                    "--top-k", "2", "--output", str(output)], capture_output=True, check=True)
    for name in ("fingerprint_comparison.csv", "pipeline_input.csv"):
        assert (output / name).read_bytes() == (tmp_path / "runs/run/analog_search" / name).read_bytes()


def test_svr_native_wrapper_with_mock_external_predictor(tmp_path):
    if not (DRUG_REPO / "run_docking.py").is_file():
        pytest.skip("native SVR wrapper required")
    poses = tmp_path / "poses.csv"
    write_csv(poses, [{"molecule_id": "id1", "docking_status": "completed",
                       "vina_ligand_pdbqt": "ligand.pdbqt", "vina_pose_pdbqt": "pose.pdbqt"}])
    for name in ("ligand.pdbqt", "pose.pdbqt", "model.joblib", "meta.json"):
        (tmp_path / name).touch()
    converter = tmp_path / "obabel"
    converter.write_text(f"""#!{sys.executable}
import sys
from pathlib import Path
next(p for p in (Path(x) for x in sys.argv[1:]) if p.suffix == ".mol2").write_text("MOCK")
""")
    converter.chmod(0o755)
    (tmp_path / "predict.py").write_text("""
import sys
from pathlib import Path
Path(sys.argv[sys.argv.index("--output")+1]).write_text("ligand_id,predicted_affinity_kcal_mol\\nid1,-7.0\\nid1,-8.0\\n")
""")
    (tmp_path / "vina.json").write_text(json.dumps({"affinity": {
        "enabled": True, "model": "svr_fp_pose", "project_dir": str(tmp_path),
        "script": "predict.py", "svr_model": "model.joblib", "svr_meta": "meta.json",
        "python_bin": sys.executable, "obabel_bin": str(converter),
    }}))
    config = experiment(tmp_path, ["svr"], {"tools": {"drug_repurposing": tool(DRUG_REPO, "run_docking.py")}},
                        protocol={"screening": {"vina_config": "vina.json", "svr_scope": "general"}},
                        inputs={"vina_results_csv": "poses.csv"})
    result = run(config)
    assert result.returncode == 0, result.stderr + "\n" + (tmp_path / "runs/run/logs/svr.log").read_text()
    with (tmp_path / "runs/run/svr/svr_scores.csv").open() as handle:
        assert list(csv.DictReader(handle)) == [{"molecule_id": "id1", "svr_score": "-8.0"}]


def test_pdb_only_docking_prepares_and_validates_once_with_mock_meeko(tmp_path):
    receptor = DRUG_REPO / "pdbs/6eif_receptor_prepared.pdbqt"
    if not receptor.is_file():
        pytest.skip("prepared 6EIF in native sibling required")
    (tmp_path / "structure.pdb").write_text(
        "\n".join(line[:66] for line in receptor.read_text().splitlines() if line.startswith("ATOM")) + "\nEND\n"
    )
    preparer = tmp_path / "prepare.py"
    preparer.write_text(f"""
from pathlib import Path
from shutil import copyfile
import sys
output = Path(sys.argv[sys.argv.index("--write_pdbqt") + 1])
copyfile({str(receptor)!r}, output)
""")
    from test_pipeline_v1 import DRUG_SCRIPT
    fake_docking = tmp_path / "dock.py"
    fake_docking.write_text(DRUG_SCRIPT)
    (tmp_path / "vina.json").write_text('{"run_vina":true}')
    conf = experiment(tmp_path, ["dock"], {"tools": {
        "drug_repurposing": tool(DRUG_REPO, str(fake_docking)),
        "receptor_prepare": tool(tmp_path, preparer.name),
    }}, protocol={"docking": {"native_config": "vina.json"}},
                      target={"id": "pdb_only", "receptor_pdb": "structure.pdb", "chain": "A",
                              "pocket": {"center": [7.8, 17.01, -47.09], "size": [20, 20, 20]}},
                      inputs={"molecules_csv": str(SAMPLE)})
    first = run(conf)
    assert first.returncode == 0, first.stderr
    target_dir = tmp_path / "runs/run/target"
    assert (target_dir / "receptor.pdbqt").is_file()
    assert json.loads((target_dir / "validation.json").read_text())["residues"] == 339
    preparer.unlink()
    second = run(conf, "--resume")
    assert second.returncode == 0, second.stderr
    assert "safely reused" in second.stdout


def test_meeko_cli_python_suffix_is_resolved_on_path():
    from pipeline.execution import tool_command

    argv, env = tool_command({"tools": {"receptor_prepare": {
        "repository": "/repo", "entrypoint": "mk_prepare_receptor.py", "entrypoint_kind": "command",
        "environment": "docking",
    }}, "execution": {}}, "receptor_prepare", ["--read_pdb", "target.pdb"])
    assert env == "docking"
    assert argv == ["conda", "run", "--no-capture-output", "-n", "docking",
                    "mk_prepare_receptor.py", "--read_pdb", "target.pdb"]


def test_mock_v2_screening_matches_legacy_screening_exports(fake_screening):
    import run_pipeline as legacy

    root, target, protocol, tools, _ = fake_screening
    source = root / "molecules.csv"
    conf = load_v2(experiment(root, ["screening"], tools, target=target, protocol=protocol,
                              inputs={"molecules_csv": str(source)}))
    execute(conf, dry_run=False, preflight=False, resume=False)

    old = {
        "run_id": "legacy", "input_csv": str(source), "receptor_pdbqt": str(root / "receptor.pdbqt"),
        "receptor_pdb": None, "pocket": target["pocket"], "molecular_filters_config": None,
        "vina_config": str(root / "vina.json"),
        "evaluation": {"run_boltz": False, "boltz_msa_mode": "empty"},
        "commercial_search": {"enabled": False},
    }
    old["start_from"] = "evaluate"
    old = legacy.load_experiment_config(dump(root / "legacy.yaml", old))
    checked = legacy.preflight(old, tools, check_environments=False)
    native = legacy.run_workflow(old, tools, root / "runs", checked, False)
    legacy._mark_chemist_boundary(native)
    for artifact in ("01_filtering/accepted.csv", "02_original_evaluation/output/final_results.csv",
                     "final/candidates_for_chemist.csv"):
        assert (native / artifact).read_bytes() == (conf.root / artifact).read_bytes()


def test_mock_campaign_empty_screening_skips_commercial_dependencies(fake_screening):
    root, target, protocol, tools, _ = fake_screening
    write_csv(root / "empty_pool.csv", [{"molecule_id": "discard", "SMILES": "REJECT"}])
    del tools["tools"]["commercial_search"]
    config = load_v2(experiment(root, ["screening", "commercial_followup"], tools, target=target,
                                protocol=protocol, inputs={"molecules_csv": "empty_pool.csv",
                                                           "approval_csv": "missing_approval.csv"}))
    execute(config, dry_run=False, preflight=False, resume=False)
    data = json.loads((config.root / "workflow.json").read_text())
    assert data["status"] == "completed_empty"
    assert data["stages"]["commercial_followup"]["status"] == "skipped"
    assert len((config.root / "final/final_commercial_candidates.csv").read_text().splitlines()) == 1


def test_ranked_artifact_routes_to_analogue_search(tmp_path):
    conf = experiment(tmp_path, ["rank", "analog_search"], {},
                      inputs={"evaluation_csv": "native.csv"})
    rank_step, analog_step = plan(load_v2(conf))
    assert analog_step.source == rank_step.outputs[0]
    assert analog_step.internal_source


def test_native_template_validation_preserves_non_a_chain_coordinates(tmp_path):
    source = DRUG_REPO / "pdbs/6eif_receptor_prepared.pdbqt"
    if not source.is_file():
        pytest.skip("prepared 6EIF in native sibling required")
    records = [line for line in source.read_text().splitlines() if line.startswith("ATOM  ")]
    receptor = tmp_path / "chain_B.pdbqt"
    receptor.write_text("\n".join(line[:21] + "B" + line[22:] for line in records) + "\n")
    report = tmp_path / "validation.json"
    native = tmp_path / "screening_chain_A.pdb"
    result = subprocess.run(
        [sys.executable, str(ROOT / "adapters/native_api.py"), "--repository", str(DRUG_REPO),
         "target", "--prepared", str(receptor), "--chain", "B", "--center=7.8,17.01,-47.09",
         "--report", str(report), "--screening-pdb", str(native), "--screening", "--docking"],
        capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr
    mapping = json.loads(report.read_text())
    assert mapping["chain"] == "B" and mapping["screening_template"]["protein_id"] == "A"
    assert mapping["screening_template"]["contacts_count"] == 15
    copied = [line[30:54] for line in native.read_text().splitlines() if line.startswith("ATOM  ")]
    assert copied == [line[30:54] for line in records]


def test_cli_infrastructure_override_plans_checks_runs_and_resumes(tmp_path):
    profile_dir = tmp_path / "profiles"
    worker = profile_dir / "worker"
    worker.mkdir(parents=True)
    (worker / "test_admet.py").write_text("""
from pathlib import Path
import argparse

parser = argparse.ArgumentParser()
for flag in ("input", "output-dir", "smiles-column", "batch-size"):
    parser.add_argument("--" + flag)
args = parser.parse_args()
assert Path.cwd().name == "worker"
output = Path(args.output_dir) / "native"
output.mkdir(parents=True, exist_ok=False)
for name in ("predictions.csv", "predictions_admet_only.csv", "invalid_smiles.csv", "summary.json"):
    (output / name).write_text("test")
""")
    config = experiment(tmp_path, ["admet_ai"], {}, inputs={"molecules_csv": str(SAMPLE)})
    original = config.read_bytes()
    (tmp_path / "infrastructure.yaml").unlink()
    profile = {"tools": {"admet_ai": {**tool(worker, "test_admet.py"), "repository": "worker"}}}
    dump(profile_dir / "hpc.yaml", profile)
    override = ("--infrastructure", "profiles/hpc.yaml")
    for mode in ("--dry-run", "--preflight"):
        result = run(config, *override, mode)
        assert result.returncode == 0, result.stderr
        assert not (tmp_path / "runs").exists()
    execution = run(config, *override)
    assert execution.returncode == 0, execution.stderr
    receipt = json.loads((tmp_path / "runs/run/workflow.json").read_text())
    assert receipt["identity"]["experiment"]["infrastructure"] == str(profile_dir / "hpc.yaml")
    resume = run(config, *override, "--resume")
    assert resume.returncode == 0, resume.stderr
    assert "safely reused" in resume.stdout

    dump(profile_dir / "other.yaml", profile)
    mismatch = run(config, "--infrastructure", "profiles/other.yaml", "--resume")
    assert mismatch.returncode == 1
    assert "configuration changed" in mismatch.stderr

    profile["resources"] = {"commercial_cpus": 2}
    dump(profile_dir / "hpc.yaml", profile)
    mismatch = run(config, *override, "--resume")
    assert mismatch.returncode == 1
    assert "configuration changed" in mismatch.stderr
    assert config.read_bytes() == original


def test_cli_infrastructure_override_rejects_legacy(tmp_path):
    config = dump(tmp_path / "legacy.yaml", {"run_id": "legacy"})
    result = run(config, "--infrastructure", "profile.yaml", "--dry-run")
    assert result.returncode == 1
    assert "--infrastructure requires schema_version: 2" in result.stderr


def test_boltz_runtime_pin_reaches_screening_and_direct_launchers(tmp_path):
    from adapters import drug_repurposing, standalone

    pin = {"BOLTZ_EXPECTED_VERSION": "2.2.1", "BOLTZ_EXPECTED_REPOSITORY": "/new/boltz"}
    tools = {"execution": {}, "paths": {}, "resources": {"boltz_num_gpus": 2, "boltz_gpu_ids": [0, 1]},
             "tools": {"boltz2": {"repository": str(DRUG_REPO), "entrypoint": "run_boltz_only.py",
                                   "environment": "boltz2_updated", "environment_variables": pin},
                       "drug_repurposing": {"repository": str(DRUG_REPO), "entrypoint": "run_docking.py",
                                            "environment": "repurposing_full"}}}
    pocket = {"center": [1, 2, 3], "size": [20, 20, 20]}
    exp = {"pocket": pocket, "receptor_pdbqt": str(tmp_path / "receptor.pdbqt"),
           "evaluation": {"run_boltz": True, "boltz_environment": "boltz2_updated"}}
    screening = drug_repurposing.command(tools, exp, "rescreen", tmp_path / "input.csv", tmp_path,
                                         "native", tmp_path / "screening.log")
    direct = standalone.boltz(tools, tmp_path / "input.csv", tmp_path / "receptor.pdbqt",
                              tmp_path / "template.yaml", {"pocket": pocket}, {}, tmp_path)
    for spec in (screening, direct):
        assert spec.env == pin
        assert spec.argv[spec.argv.index("--boltz-conda-env") + 1] == "boltz2_updated"
    assert "--logical-gpu-ids" in direct.argv


@pytest.mark.parametrize(("target_id", "protocol_name"), [
    ("4ah6", "spacelight_rescreen.yaml"),
    ("6pcf", "spacelight_rescreen.yaml"),
    ("8ppr", "spacelight_rescreen.yaml"),
    ("future_protein", "reference.yaml"),
])
def test_global_svr_preflight_uses_shared_model(fake_screening, target_id, protocol_name, capsys, monkeypatch):
    root, target, protocol, tools, _ = fake_screening
    target["id"] = target_id
    shared = yaml.safe_load((ROOT / "configs/protocols" / protocol_name).read_text())
    assert shared["screening"]["svr_scope"] == "general"
    assert not shared["screening"].get("svr_targets")
    protocol["screening"]["svr_scope"] = shared["screening"]["svr_scope"]
    native = {"run_vina": True, "exhaustiveness": 8, "n_poses": 5, "boltz_vina_quantile": 0.25,
              "affinity": {"enabled": True, "model": "svr_fp_pose", "project_dir": str(root),
                           "script": "predict.py", "svr_model": "global.joblib", "svr_meta": "global.json",
                           "selection": "min", "fallback_to_vina": False}}
    for filename in ("predict.py", "global.joblib", "global.json"):
        (root / filename).touch()
    (root / "vina.json").write_text(json.dumps(native))
    config = load_v2(experiment(root, ["rescreen"], tools, target=target, protocol=protocol,
                                inputs={"commercial_pool_csv": "molecules.csv"}))
    effective, dependencies = vina_settings(config, plan(config)[0])
    expected = json.loads(json.dumps(native))
    expected["affinity"].update(script=str(root / "predict.py"), svr_model=str(root / "global.joblib"),
                                svr_meta=str(root / "global.json"))
    assert effective == expected  # No changes to native settings or selection parameters.
    assert root / "global.joblib" in dependencies and root / "global.json" in dependencies
    # The fixture has CLI doubles instead of importable scientific packages.
    monkeypatch.setattr("pipeline.workflow_v2.check_imports", lambda *args, **kwargs: None)
    execute(config, dry_run=False, preflight=True, resume=False)
    output = capsys.readouterr().out
    assert f"[svr] scope=general target={target_id}" in output
    assert "preflight_ok" in output
    assert not config.root.exists()


@pytest.mark.parametrize("scope", ["general", "target"])
def test_target_specific_svr_overrides_global_and_requires_verified_poses(tmp_path, scope):
    native = {"affinity": {"enabled": True, "model": "svr_fp_pose", "project_dir": str(tmp_path),
                           "script": "predict.py", "svr_model": "global.joblib", "svr_meta": "global.json"}}
    (tmp_path / "vina.json").write_text(json.dumps(native))
    for filename in ("predict.py", "global.joblib", "global.json", "specific.joblib", "specific.json"):
        (tmp_path / filename).touch()
    target = {"id": "future_specific", "svr": {"svr_model": "specific.joblib", "svr_meta": "specific.json"}}
    protocol = {"screening": {"vina_config": "vina.json", "svr_scope": scope}}
    conf = experiment(tmp_path, ["svr"], {}, target=target, protocol=protocol,
                      inputs={"vina_results_csv": "poses.csv", "poses_target": "future_specific"})
    config = load_v2(conf)
    effective, dependencies = vina_settings(config, plan(config)[0])
    assert effective["affinity"]["svr_model"] == str(tmp_path / "specific.joblib")
    assert effective["affinity"]["svr_meta"] == str(tmp_path / "specific.json")
    assert tmp_path / "global.joblib" not in dependencies
    config.experiment["inputs"]["poses_target"] = "another_protein"
    with pytest.raises(ConfigError, match="Set inputs.poses_target to future_specific"):
        vina_settings(config, plan(config)[0])
    config.experiment["inputs"]["poses_target"] = "future_specific"
    del config.target["svr"]["svr_meta"]
    with pytest.raises(ConfigError, match="target.svr requires svr_meta"):
        vina_settings(config, plan(config)[0])


def test_legacy_svr_allowlist_and_general_scope_validation(tmp_path):
    native = {"affinity": {"enabled": True, "model": "svr_fp_pose", "project_dir": str(tmp_path),
                           "script": "predict.py", "svr_model": "global.joblib", "svr_meta": "global.json"}}
    (tmp_path / "vina.json").write_text(json.dumps(native))
    for filename in ("predict.py", "global.joblib", "global.json"):
        (tmp_path / filename).touch()
    screening = {"vina_config": "vina.json", "svr_targets": ["registered"]}
    path = experiment(tmp_path, ["svr"], {}, target={"id": "registered"}, protocol={"screening": screening},
                      inputs={"vina_results_csv": "poses.csv", "poses_target": "registered"})
    config = load_v2(path)
    effective, _ = vina_settings(config, plan(config)[0])
    assert effective["affinity"]["svr_model"] == str(tmp_path / "global.joblib")
    config.experiment["inputs"]["poses_target"] = "other"
    with pytest.raises(ConfigError, match="Set inputs.poses_target to registered"):
        vina_settings(config, plan(config)[0])
    screening["svr_scope"] = "general"
    dump(tmp_path / "protocol.yaml", {"screening": screening})
    with pytest.raises(ConfigError, match="general requires omitting screening.svr_targets"):
        load_v2(path)
    screening["svr_targets"] = []
    dump(tmp_path / "protocol.yaml", {"screening": screening})
    config = load_v2(path)
    vina_settings(config, plan(config)[0])
