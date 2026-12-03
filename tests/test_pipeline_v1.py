from __future__ import annotations

import csv
import json
from pathlib import Path
import subprocess
import sys

import pytest
import yaml

from pipeline.config import ConfigError, load_experiment_config
from pipeline.execution import tool_command
from pipeline.reporting import validate_commercial_relationship


ROOT = Path(__file__).parents[1]


FILTER_SCRIPT = r'''
import argparse, csv
from pathlib import Path
p=argparse.ArgumentParser(); p.add_argument("--input-csv"); p.add_argument("--output-csv"); p.add_argument("--config"); a=p.parse_args()
with open(a.input_csv, newline="") as h: rows=list(csv.DictReader(h)); fields=list(rows[0].keys()) if rows else ["molecule_id","SMILES"]
if "molecule_id" not in fields: fields.insert(0,"molecule_id")
accepted=[]; rejected=[]
for i,row in enumerate(rows,1):
    row["molecule_id"]=row.get("molecule_id") or f"MF-{i:04d}"
    (rejected if row.get("SMILES")=="REJECT" else accepted).append(row)
out=Path(a.output_csv); out.parent.mkdir(parents=True,exist_ok=True)
def write(path, data, names):
    with open(path,"w",newline="") as h:
        w=csv.DictWriter(h,fieldnames=names); w.writeheader(); w.writerows(data)
write(out,accepted,fields); write(out.with_name(out.stem+"_rejected.csv"),rejected,fields)
write(out.with_name(out.stem+"_summary.csv"),[{"stage":"fake","accepted_count":len(accepted)}],["stage","accepted_count"])
'''


DRUG_SCRIPT = r'''
import argparse, csv
from pathlib import Path
p=argparse.ArgumentParser()
for name in ("input-csv","receptor-ready-pdbqt","receptor-pdb","pocket-center","pocket-size","runs-root","run-id","vina-config","boltz-conda-env","boltz-msa-mode","boltz-msa-cache-dir","boltz-msa-path","boltz-max-molecules","boltz-vina-quantile"): p.add_argument("--"+name)
for name in ("run-boltz","no-prompt","allow-non-protonated-receptor"): p.add_argument("--"+name,action="store_true")
a=p.parse_args()
with open(a.input_csv,newline="") as h: rows=list(csv.DictReader(h))
out=Path(a.runs_root)/a.run_id/"output"; out.mkdir(parents=True,exist_ok=True)
result=[]
for rank,row in enumerate(rows,1):
    result.append({**row,"smiles":row.get("smiles") or row.get("SMILES"),"vina_score":-8-rank,"svr_score":-7-rank,"selection_score":-7-rank,"selection_score_method":"svr","status":"completed","final_score":10-rank,"final_rank":rank})
fields=list(result[0].keys()) if result else ["molecule_id","smiles","vina_score","svr_score","selection_score","selection_score_method","status","final_score","final_rank"]
def write(name,data):
    with open(out/name,"w",newline="") as h:
        w=csv.DictWriter(h,fieldnames=fields); w.writeheader(); w.writerows(data)
write("vina_results.csv",result); write("final_results.csv",result); write("selected_candidates.csv",result)
'''


COMMERCIAL_SCRIPT = r'''
import argparse, csv
from pathlib import Path
p=argparse.ArgumentParser(); p.add_argument("command")
for name in ("input","providers","mode","threshold","top-k","cpus","chunk-size","index-root","local-cache","output"): p.add_argument("--"+name)
a=p.parse_args(); out=Path(a.output); out.mkdir(parents=True,exist_ok=True)
with open(a.input,newline="") as h: source=list(csv.DictReader(h))
relations=[]
for row in source:
    relations.append({"candidate_id":"CAS-0000001","query_molecule_id":row["molecule_id"],"query_smiles":row.get("smiles") or row.get("SMILES"),"catalog_id":"Z1","analogue_smiles":"CCO","canonical_smiles":"CCO","morgan_tanimoto":"0.8","rdkit_path_tanimoto":"0.9","morgan_rank":"1","rdkit_path_rank":"1","provider":"enamine","product_url":"https://example/Z1"})
fields=["candidate_id","query_molecule_id","query_smiles","catalog_id","analogue_smiles","canonical_smiles","morgan_tanimoto","rdkit_path_tanimoto","morgan_rank","rdkit_path_rank","provider","product_url"]
with open(out/"fingerprint_comparison.csv","w",newline="") as h: w=csv.DictWriter(h,fieldnames=fields); w.writeheader(); w.writerows(relations)
with open(out/"pipeline_input.csv","w",newline="") as h: w=csv.DictWriter(h,fieldnames=["SMILES","molecule_id"]); w.writeheader(); w.writerow({"SMILES":"CCO","molecule_id":"CAS-0000001"}) if relations else None
'''


def write_csv(path: Path, rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = list(rows[0]) if rows else ["molecule_id", "SMILES"]
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


@pytest.fixture()
def project(tmp_path: Path) -> dict[str, Path]:
    repositories = {}
    for name, script_name, content in (
        ("filters", "run_filters.py", FILTER_SCRIPT),
        ("drug", "run_docking.py", DRUG_SCRIPT),
        ("commercial", "commercial.py", COMMERCIAL_SCRIPT),
    ):
        repository = tmp_path / name
        repository.mkdir()
        (repository / script_name).write_text(content)
        repositories[name] = repository
    index = tmp_path / "indices"
    index.mkdir()
    (index / "metadata.json").write_text('{"version":"fake"}')
    receptor = tmp_path / "receptor.pdbqt"
    receptor.write_text("ATOM\n")
    input_csv = tmp_path / "molecules.csv"
    write_csv(input_csv, [
        {"molecule_id": "q1", "SMILES": "CCO", "source": "generated"},
        {"molecule_id": "q2", "SMILES": "CCN", "source": "generated"},
    ])
    tools = {
        "execution": {"mechanism": "direct", "conda_executable": "conda"},
        "tools": {
            "molecular_filters": {"repository": str(repositories["filters"]), "executable": sys.executable, "entrypoint": "run_filters.py"},
            "drug_repurposing": {"repository": str(repositories["drug"]), "executable": sys.executable, "entrypoint": "run_docking.py"},
            "commercial_search": {"repository": str(repositories["commercial"]), "executable": sys.executable, "entrypoint": "commercial.py"},
        },
        "paths": {"commercial_index_root": str(index), "commercial_local_cache": str(tmp_path / "cache"), "boltz_msa_cache": str(tmp_path / "msa")},
        "resources": {"commercial_cpus": 1},
    }
    experiment = {
        "run_id": "test_run", "input_csv": str(input_csv),
        "receptor_pdbqt": str(receptor), "receptor_pdb": None,
        "molecular_filters_config": None, "vina_config": None,
        "pocket": {"center": [1, 2, 3], "size": [20, 20, 20]},
        "evaluation": {"run_boltz": True, "boltz_environment": "boltz2", "boltz_msa_mode": "auto"},
        "commercial_search": {"enabled": True, "providers": ["enamine"], "mode": "topk", "top_k": 2, "threshold": 0.5, "chunk_size": 10000, "cpus": 1},
    }
    tools_path = tmp_path / "tools.yaml"; tools_path.write_text(yaml.safe_dump(tools))
    experiment_path = tmp_path / "experiment.yaml"; experiment_path.write_text(yaml.safe_dump(experiment))
    return {"root": tmp_path, "tools": tools_path, "experiment": experiment_path, "input": input_csv}


def invoke(project: dict[str, Path], *extra: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(ROOT / "run_pipeline.py"), "--config", str(project["experiment"]),
         "--tools-config", str(project["tools"]), "--runs-root", str(project["root"] / "runs"), *extra],
        cwd=ROOT, capture_output=True, text=True, check=False,
    )


def test_fake_end_to_end_preserves_one_to_many_lineage(project: dict[str, Path]) -> None:
    result = invoke(project)
    assert result.returncode == 0, result.stderr
    final = project["root"] / "runs" / "test_run" / "final"
    with (final / "final_commercial_candidates.csv").open() as handle:
        candidates = list(csv.DictReader(handle))
    with (final / "final_commercial_lineage.csv").open() as handle:
        lineage = list(csv.DictReader(handle))
    assert len(candidates) == 1
    assert len(lineage) == 2
    assert {row["query_molecule_id"] for row in lineage} == {"q1", "q2"}
    assert {row["candidate_id"] for row in lineage} == {"CAS-0000001"}
    assert all(row["original__vina_score"] for row in lineage)
    assert all(row["commercial__vina_score"] for row in lineage)
    manifest = json.loads((project["root"] / "runs" / "test_run" / "manifest.json").read_text())
    original = manifest["stages"]["02_original_evaluation"]["command"]
    commercial = manifest["stages"]["05_commercial_evaluation"]["command"]
    for option in ("--receptor-ready-pdbqt", "--pocket-center=1.0,2.0,3.0", "--pocket-size=20.0,20.0,20.0"):
        assert option in original and option in commercial


def test_safe_resume_reuses_verified_outputs(project: dict[str, Path]) -> None:
    assert invoke(project).returncode == 0
    result = invoke(project, "--resume")
    assert result.returncode == 0
    assert "safely reused from manifest" in result.stdout


def test_resume_rejects_changed_configuration(project: dict[str, Path]) -> None:
    assert invoke(project).returncode == 0
    data = yaml.safe_load(project["experiment"].read_text())
    data["commercial_search"]["top_k"] = 3
    project["experiment"].write_text(yaml.safe_dump(data))
    result = invoke(project, "--resume")
    assert result.returncode == 1
    assert "configuration changed" in result.stderr


def test_resume_rejects_modified_completed_output(project: dict[str, Path]) -> None:
    assert invoke(project).returncode == 0
    accepted = project["root"] / "runs" / "test_run" / "01_filtering" / "accepted.csv"
    accepted.write_text(accepted.read_text() + "\n")
    result = invoke(project, "--resume")
    assert result.returncode == 1
    assert "integrity or signature changed" in result.stderr


def test_dry_run_does_not_create_experiment(project: dict[str, Path]) -> None:
    result = invoke(project, "--dry-run")
    assert result.returncode == 0
    assert "01 -> 02 -> 03 -> 04 -> 05 -> final" in result.stdout
    assert "repurposing" not in result.stderr
    assert not (project["root"] / "runs" / "test_run").exists()


def test_commercial_disabled_finishes_after_original_evaluation(project: dict[str, Path]) -> None:
    data = yaml.safe_load(project["experiment"].read_text())
    data["commercial_search"]["enabled"] = False
    project["experiment"].write_text(yaml.safe_dump(data))
    result = invoke(project)
    assert result.returncode == 0, result.stderr
    summary = json.loads((project["root"] / "runs" / "test_run" / "summary.json").read_text())
    assert summary["reason"] == "Commercial search disabled"


def test_empty_initial_pool_is_successful(project: dict[str, Path]) -> None:
    write_csv(project["input"], [{"molecule_id": "q1", "SMILES": "REJECT"}])
    result = invoke(project)
    assert result.returncode == 0, result.stderr
    summary = json.loads((project["root"] / "runs" / "test_run" / "summary.json").read_text())
    assert summary["status"] == "completed_empty"


def test_preflight_rejects_missing_commercial_index(project: dict[str, Path]) -> None:
    data = yaml.safe_load(project["tools"].read_text())
    data["paths"]["commercial_index_root"] = str(project["root"] / "missing")
    project["tools"].write_text(yaml.safe_dump(data))
    result = invoke(project, "--preflight")
    assert result.returncode == 1
    assert "production index not found" in result.stderr


def test_config_rejects_invalid_pocket(tmp_path: Path) -> None:
    path = tmp_path / "bad.yaml"
    path.write_text(yaml.safe_dump({
        "run_id": "x", "input_csv": "x.csv", "receptor_pdbqt": "r.pdbqt",
        "pocket": {"center": [1, 2], "size": [20, 20, 20]},
    }))
    with pytest.raises(ConfigError, match="three numbers"):
        load_experiment_config(path)


def test_conda_command_uses_correct_environment(tmp_path: Path) -> None:
    tools = {"execution": {"conda_executable": "mamba"}, "tools": {
        "drug_repurposing": {"repository": str(tmp_path), "environment": "repurposing_full", "entrypoint": "run_docking.py"}
    }}
    command, environment = tool_command(tools, "drug_repurposing", ["--help"])
    assert command[:5] == ["mamba", "run", "--no-capture-output", "-n", "repurposing_full"]
    assert command[5] == "python"
    assert environment == "repurposing_full"


def test_commercial_relationship_rejects_orphan_candidate(tmp_path: Path) -> None:
    comparison = tmp_path / "comparison.csv"
    pipeline = tmp_path / "pipeline.csv"
    write_csv(comparison, [{"candidate_id": "CAS-1", "query_molecule_id": "q1", "canonical_smiles": "CC"}])
    write_csv(pipeline, [{"molecule_id": "CAS-2", "SMILES": "CC"}])
    with pytest.raises(Exception, match="lineage mismatch"):
        validate_commercial_relationship(comparison, pipeline)


def test_external_process_failure_is_recorded(project: dict[str, Path]) -> None:
    tools = yaml.safe_load(project["tools"].read_text())
    script = Path(tools["tools"]["molecular_filters"]["repository"]) / "run_filters.py"
    script.write_text("raise SystemExit(7)\n")
    result = invoke(project)
    assert result.returncode == 1
    assert "exit code 7" in result.stderr
    summary = json.loads((project["root"] / "runs" / "test_run" / "summary.json").read_text())
    assert summary["status"] == "failed"
    assert summary["failed_stage"] == "01_filtering"


def test_missing_scientific_output_stops_pipeline(project: dict[str, Path]) -> None:
    tools = yaml.safe_load(project["tools"].read_text())
    script = Path(tools["tools"]["drug_repurposing"]["repository"]) / "run_docking.py"
    script.write_text("raise SystemExit(0)\n")
    result = invoke(project)
    assert result.returncode == 1
    assert "Required stage output not found" in result.stderr


def test_relative_paths_resolve_from_configuration_file(tmp_path: Path) -> None:
    config_dir = tmp_path / "configs"
    config_dir.mkdir()
    path = config_dir / "experiment.yaml"
    path.write_text(yaml.safe_dump({
        "run_id": "relative", "input_csv": "../molecules.csv",
        "receptor_pdbqt": "../receptor.pdbqt",
        "pocket": {"center": [1, 2, 3], "size": [20, 20, 20]},
    }))
    loaded = load_experiment_config(path)
    assert loaded["input_csv"] == str((tmp_path / "molecules.csv").resolve())
    assert loaded["receptor_pdbqt"] == str((tmp_path / "receptor.pdbqt").resolve())


def test_missing_ids_are_generated_and_preserved(project: dict[str, Path]) -> None:
    write_csv(project["input"], [{"SMILES": "CCO"}])
    data = yaml.safe_load(project["experiment"].read_text())
    data["commercial_search"]["enabled"] = False
    project["experiment"].write_text(yaml.safe_dump(data))
    result = invoke(project)
    assert result.returncode == 0, result.stderr
    final = project["root"] / "runs" / "test_run" / "final" / "final_original_candidates.csv"
    with final.open() as handle:
        rows = list(csv.DictReader(handle))
    assert rows[0]["molecule_id"] == "MF-0001"
