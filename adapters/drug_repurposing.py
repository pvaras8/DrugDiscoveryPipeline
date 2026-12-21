"""drug-repurposing protocol CLI adapter."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

from pipeline.execution import CommandSpec, make_spec


def command(
    tools: dict[str, Any], experiment: dict[str, Any], stage: str,
    input_csv: Path, experiment_root: Path, native_run_id: str, log_path: Path,
) -> CommandSpec:
    pocket = experiment["pocket"]
    evaluation = experiment["evaluation"]
    arguments = [
        "--input-csv", str(input_csv.resolve()),
        "--receptor-ready-pdbqt", str(Path(experiment["receptor_pdbqt"]).resolve()),
        f"--pocket-center={','.join(str(value) for value in pocket['center'])}",
        f"--pocket-size={','.join(str(value) for value in pocket['size'])}",
        "--runs-root", str(experiment_root.resolve()),
        "--run-id", native_run_id,
        "--no-prompt",
    ]
    if experiment.get("receptor_pdb"):
        arguments.extend(["--receptor-pdb", str(Path(experiment["receptor_pdb"]).resolve())])
    if experiment.get("vina_config"):
        arguments.extend(["--vina-config", str(Path(experiment["vina_config"]).resolve())])
    if evaluation.get("run_boltz", True):
        arguments.extend([
            "--run-boltz",
            "--boltz-conda-env", str(evaluation.get("boltz_environment", "boltz2")),
            "--boltz-msa-mode", str(evaluation.get("boltz_msa_mode", "auto")),
        ])
        if evaluation.get("boltz_python_executable"):
            arguments.extend(["--boltz-python-executable", str(evaluation["boltz_python_executable"])])
        msa_cache = tools.get("paths", {}).get("boltz_msa_cache")
        if msa_cache:
            arguments.extend(["--boltz-msa-cache-dir", str(Path(msa_cache).resolve())])
        if evaluation.get("boltz_msa_path"):
            arguments.extend(["--boltz-msa-path", str(Path(evaluation["boltz_msa_path"]).resolve())])
    if evaluation.get("boltz_max_molecules") is not None:
        arguments.extend(["--boltz-max-molecules", str(evaluation["boltz_max_molecules"])])
    if evaluation.get("boltz_vina_quantile") is not None:
        arguments.extend(["--boltz-vina-quantile", str(evaluation["boltz_vina_quantile"])])
    if evaluation.get("allow_non_protonated_receptor", False):
        arguments.append("--allow-non-protonated-receptor")
    spec = make_spec(stage, tools, "drug_repurposing", arguments, log_path)
    if evaluation.get("run_boltz", True):
        boltz_env = tools["tools"].get("boltz2", {}).get("environment_variables", {})
        boltz_env = {str(key): str(value) for key, value in boltz_env.items() if str(key).startswith("BOLTZ_")}
        spec = replace(spec, env={**spec.env, **boltz_env})
    return spec


def output_directory(experiment_root: Path, native_run_id: str) -> Path:
    return experiment_root / native_run_id / "output"


def required_outputs(experiment_root: Path, native_run_id: str) -> list[Path]:
    output = output_directory(experiment_root, native_run_id)
    return [output / "vina_results.csv", output / "final_results.csv", output / "selected_candidates.csv"]
