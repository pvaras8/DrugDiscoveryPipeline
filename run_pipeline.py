#!/usr/bin/env python3
"""Run DrugDiscoveryPipeline V1."""

from __future__ import annotations

import argparse
import csv
import json
import os
from pathlib import Path
import sys
from typing import Any, Callable

import yaml

from adapters import commercial_search, drug_repurposing, molecular_filters, pockliggpt
from pipeline import __version__
from pipeline.config import (
    ConfigError,
    load_experiment_config,
    load_tools_config,
    load_yaml,
    public_config,
)
from pipeline.execution import (
    CommandSpec,
    Executor,
    StageExecutionError,
    environment_available,
    named_environment_available,
)
from pipeline.manifest import (
    RunManifest,
    atomic_json,
    git_identity,
    sha256_file,
    stable_hash,
)
from pipeline.reporting import (
    OutputValidationError,
    build_lineage,
    copy_csv,
    read_rows,
    require_columns,
    row_count,
    validate_commercial_relationship,
    write_empty_candidates,
    write_empty_lineage,
    write_candidates_for_chemist,
    resolve_approved_molecules,
    validate_selected_candidates,
)


class PreflightError(RuntimeError):
    """Raised when execution prerequisites are not satisfied."""


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Deterministic drug-discovery workflow")
    parser.add_argument("--config", required=True, type=Path, help="Experiment YAML")
    parser.add_argument("--tools-config", type=Path, help="Infrastructure YAML for legacy experiments")
    parser.add_argument("--infrastructure", type=Path, help="Override the infrastructure YAML for v2 experiments")
    parser.add_argument("--runs-root", type=Path, help="Override the run output root")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="Print the resolved workflow only")
    mode.add_argument("--preflight", action="store_true", help="Validate prerequisites only")
    parser.add_argument("--resume", action="store_true", help="Safely resume a compatible run")
    parser.add_argument("--retry-failed", action="store_true", help="Archive and retry incomplete v2 stages (requires --resume)")
    return parser.parse_args()


def _csv_identity(path: Path) -> dict[str, Any]:
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            raise PreflightError(f"Input CSV has no header: {path}")
        rows = list(reader)
    if "SMILES" not in reader.fieldnames:
        raise PreflightError(f"MolecularFilters requires an uppercase SMILES column: {path}")
    identifiers = [str(row.get("molecule_id", "")).strip() for row in rows]
    populated = [value for value in identifiers if value]
    if len(populated) != len(set(populated)):
        raise PreflightError(f"Input contains duplicate molecule_id values: {path}")
    return {"path": str(path), "sha256": sha256_file(path), "rows": len(rows), "headers": reader.fieldnames}


def _available_cpus() -> int:
    scheduler = os.environ.get("NSLOTS")
    if scheduler:
        try:
            return max(1, int(scheduler))
        except ValueError as exc:
            raise PreflightError(f"Invalid SGE NSLOTS value: {scheduler}") from exc
    return os.cpu_count() or 1


def _commercial_cpus(tools: dict[str, Any], experiment: dict[str, Any]) -> int:
    requested = int(
        experiment["commercial_search"].get(
            "cpus", tools.get("resources", {}).get("commercial_cpus", 1)
        )
    )
    available = _available_cpus()
    if requested < 1 or requested > 64:
        raise PreflightError("Commercial search CPUs must be between 1 and 64")
    if requested > available:
        raise PreflightError(
            f"Commercial search requests {requested} CPUs, but this job exposes {available}"
        )
    return requested


def preflight(
    experiment: dict[str, Any], tools: dict[str, Any], check_environments: bool,
) -> dict[str, Any]:
    start_from = experiment["start_from"]
    stop = experiment.get("generation", {}).get("stop_after")
    screening = start_from not in {"train", "generate"} or stop not in {"training", "generation"}
    if start_from in {"legacy", "evaluate"}:
        input_identity = _csv_identity(Path(experiment["input_csv"]))
    elif start_from == "commercial":
        approval_path = Path(experiment["commercial_search"]["approval_csv"])
        if not approval_path.is_file():
            raise PreflightError(f"Approval CSV not found: {approval_path}")
        source_root = Path(experiment["commercial_search"]["source_experiment"])
        for required_source in (
            source_root / "experiment.yaml",
            source_root / "final" / "candidates_for_chemist.csv",
        ):
            if not required_source.is_file():
                raise PreflightError(f"Required source experiment artifact not found: {required_source}")
        with approval_path.open(newline="", encoding="utf-8-sig") as handle:
            approval_reader = csv.DictReader(handle)
            approval_rows = list(approval_reader)
        input_identity = {
            "path": str(approval_path), "sha256": sha256_file(approval_path),
            "rows": len(approval_rows), "headers": approval_reader.fieldnames or [],
        }
    else:
        metadata = experiment["generation"].get("reward_metadata")
        input_identity = (
            {"path": metadata, "sha256": sha256_file(Path(metadata))}
            if metadata else {"source": "training output"}
        )
    scientific_files = ("receptor_pdbqt", "receptor_pdb", "molecular_filters_config", "vina_config")
    for key in scientific_files if screening else ("receptor_pdbqt",) if start_from == "train" else ():
        value = experiment.get(key)
        if value and not Path(value).is_file():
            raise PreflightError(f"Required file not found ({key}): {value}")
    if start_from in {"train", "generate"}:
        required_tool_names = {"pockliggpt_generate"} if stop != "training" else set()
        if start_from == "train":
            required_tool_names.add("pockliggpt_train")
        missing_tools = required_tool_names - set(tools["tools"])
        if missing_tools:
            raise PreflightError(f"Missing PockLigGPT tool configuration: {sorted(missing_tools)}")
        assets = ("pocket_str_path", "pocket_emb_path")
        for key in assets if stop == "training" else (*assets, "inference_config"):
            if not Path(experiment["generation"][key]).is_file():
                raise PreflightError(f"Required generation asset not found ({key})")
        if start_from == "generate" and not Path(experiment["generation"]["reward_metadata"]).is_file():
            raise PreflightError("Generation reward metadata not found")
        if start_from == "train" and not Path(experiment["generation"]["rl_config"]).is_file():
            raise PreflightError("PPO training configuration not found")
    needed_tools = {"molecular_filters", "drug_repurposing"} if screening else set()
    if (start_from == "legacy" and experiment["commercial_search"]["enabled"]) or start_from == "commercial":
        needed_tools.add("commercial_search")
    if start_from in {"train", "generate"} and stop != "training":
        needed_tools.add("pockliggpt_generate")
    if start_from == "train":
        needed_tools.add("pockliggpt_train")
    tool_status: dict[str, Any] = {}
    for name in sorted(needed_tools):
        tool = tools["tools"][name]
        repository = Path(tool["repository"])
        if not repository.is_dir():
            raise PreflightError(f"Tool repository not found ({name}): {repository}")
        entrypoint = str(tool["entrypoint"])
        if entrypoint.endswith(".py") and not (repository / entrypoint).is_file():
            raise PreflightError(f"Tool entry point not found ({name}): {repository / entrypoint}")
        identity = git_identity(repository)
        if check_environments:
            available, detail = environment_available(tools, name)
            if not available:
                raise PreflightError(f"Environment unavailable for {name}: {detail}")
            identity["environment_check"] = detail
        tool_status[name] = identity
    if not screening:
        return {"input": input_identity, "tools": tool_status, "commercial_cpus": 0,
                "available_cpus": _available_cpus()}
    default_vina = Path(tools["tools"]["drug_repurposing"]["repository"]) / "config" / "vina.json"
    effective_vina = Path(experiment.get("vina_config") or default_vina)
    if default_vina.parent.exists() and not effective_vina.is_file():
        raise PreflightError(f"Drug-repurposing Vina configuration not found: {effective_vina}")
    if effective_vina.is_file():
        try:
            vina_config = json.loads(effective_vina.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise PreflightError(f"Invalid Vina JSON configuration: {effective_vina}") from exc
        affinity = vina_config.get("affinity", {})
        if affinity.get("enabled"):
            project = Path(str(affinity.get("project_dir", effective_vina.parent)))
            required_affinity = [Path(str(affinity.get("script", "")))]
            for key in ("svr_model", "svr_meta"):
                if affinity.get(key):
                    candidate = Path(str(affinity[key]))
                    required_affinity.append(candidate if candidate.is_absolute() else project / candidate)
            missing_affinity = [str(path) for path in required_affinity if not path.is_file()]
            if missing_affinity:
                raise PreflightError(
                    "Required affinity model/configuration paths are missing: "
                    + ", ".join(missing_affinity)
                )
    commercial_needed = (
        (start_from == "legacy" and experiment["commercial_search"]["enabled"])
        or start_from == "commercial"
    )
    commercial_cpus = _commercial_cpus(tools, experiment) if commercial_needed else 0
    if start_from in {"legacy", "commercial"} and experiment["commercial_search"]["enabled"]:
        index_root = tools.get("paths", {}).get("commercial_index_root")
        if not index_root or not Path(index_root).is_dir():
            raise PreflightError(f"Commercial production index not found: {index_root}")
        if not any(Path(index_root).rglob("metadata.json")):
            raise PreflightError(f"Commercial index has no metadata.json: {index_root}")
    if experiment["evaluation"].get("run_boltz"):
        if not experiment["evaluation"].get("boltz_environment"):
            raise PreflightError("Boltz environment is required when run_boltz is enabled")
        mode = experiment["evaluation"].get("boltz_msa_mode")
        if mode == "local":
            msa_path = experiment["evaluation"].get("boltz_msa_path")
            if not msa_path or not Path(msa_path).exists():
                raise PreflightError("evaluation.boltz_msa_path is required for local MSA mode")
        elif mode == "auto" and not tools.get("paths", {}).get("boltz_msa_cache"):
            raise PreflightError("paths.boltz_msa_cache is required for automatic MSA mode")
        if check_environments and not tools["tools"]["drug_repurposing"].get("executable"):
            boltz_environment = str(experiment["evaluation"]["boltz_environment"])
            available, detail = named_environment_available(tools, boltz_environment)
            if not available:
                raise PreflightError(
                    f"Boltz environment unavailable ({boltz_environment}): {detail}"
                )
    return {
        "input": input_identity,
        "tools": tool_status,
        "commercial_cpus": commercial_cpus,
        "available_cpus": _available_cpus(),
    }


def _hash_optional(path: str | None) -> str | None:
    return sha256_file(Path(path)) if path else None


def _index_identity(tools: dict[str, Any]) -> dict[str, str]:
    root_value = tools.get("paths", {}).get("commercial_index_root")
    if not root_value:
        return {}
    root = Path(root_value)
    identity: dict[str, str] = {}
    if root.is_dir():
        for pattern in ("metadata.json", "manifest.json"):
            for path in sorted(root.rglob(pattern)):
                identity[str(path.relative_to(root))] = sha256_file(path)
    return identity


def _scientific_configurations(
    experiment: dict[str, Any], tools: dict[str, Any],
) -> dict[str, Any]:
    vina_path = Path(
        experiment.get("vina_config")
        or Path(tools["tools"]["drug_repurposing"]["repository"]) / "config" / "vina.json"
    )
    records: dict[str, Any] = {}
    for name, path in (
        ("vina", vina_path),
        ("molecular_filters", Path(experiment["molecular_filters_config"]) if experiment.get("molecular_filters_config") else None),
    ):
        if path is None:
            records[name] = {"path": None, "source": "tool defaults"}
        elif path.is_file():
            text = path.read_text(encoding="utf-8")
            try:
                contents = json.loads(text) if path.suffix.lower() == ".json" else yaml.safe_load(text)
            except (json.JSONDecodeError, yaml.YAMLError):
                contents = text
            records[name] = {"path": str(path.resolve()), "sha256": sha256_file(path), "contents": contents}
        else:
            records[name] = {"path": str(path.resolve()), "missing": True}
    return records


def build_identity(
    experiment: dict[str, Any], tools: dict[str, Any], checked: dict[str, Any],
) -> dict[str, Any]:
    generation = experiment.get("generation", {})
    generation_artifacts = {}
    strict_checkpoint_integrity = bool(generation.get("strict_checkpoint_integrity", False))
    for key in (
        "rl_config", "reward_metadata", "inference_config", "pocket_str_path",
        "pocket_emb_path", "seed_smiles_csv",
    ):
        value = generation.get(key)
        if value and Path(value).is_file():
            generation_artifacts[key] = {"path": value, "sha256": sha256_file(Path(value))}
    base_checkpoint = generation.get("base_checkpoint")
    if base_checkpoint and Path(base_checkpoint).is_file():
        checkpoint_path = Path(base_checkpoint)
        checkpoint_stat = checkpoint_path.stat()
        generation_artifacts["base_checkpoint"] = {
            "path": str(checkpoint_path),
            "file_size": checkpoint_stat.st_size,
            "modification_time_ns": checkpoint_stat.st_mtime_ns,
            "integrity_mode": "sha256" if strict_checkpoint_integrity else "metadata",
        }
        if strict_checkpoint_integrity:
            generation_artifacts["base_checkpoint"]["sha256"] = sha256_file(checkpoint_path)
    generation_identity_file = experiment.get("generation_identity_file")
    if generation_identity_file and Path(generation_identity_file).is_file():
        generation_artifacts["generation_identity"] = {
            "path": generation_identity_file,
            "sha256": sha256_file(Path(generation_identity_file)),
        }
    return {
        "adapter_version": __version__,
        "experiment": public_config(experiment),
        "tools": public_config(tools),
        "tool_git": checked["tools"],
        "inputs": {
            "molecules": checked["input"],
            "receptor_pdbqt_sha256": _hash_optional(experiment["receptor_pdbqt"]),
            "receptor_pdb_sha256": _hash_optional(experiment.get("receptor_pdb")),
            "filter_config_sha256": _hash_optional(experiment.get("molecular_filters_config")),
            "vina_config_sha256": _hash_optional(experiment.get("vina_config")),
            "commercial_index": _index_identity(tools)
            if experiment["commercial_search"]["enabled"] else {},
            "generation_artifacts": generation_artifacts,
        },
        "scientific_configurations": _scientific_configurations(experiment, tools),
    }


def _validate_outputs(paths: list[Path]) -> None:
    for path in paths:
        if not path.is_file():
            raise OutputValidationError(f"Required stage output not found: {path}")


def _signature(spec: CommandSpec, inputs: list[Path], tool_identity: dict[str, Any]) -> str:
    return stable_hash({
        "command": spec.argv,
        "cwd": str(spec.cwd),
        "environment": spec.environment,
        "environment_variables": spec.env,
        "inputs": {str(path): sha256_file(path) for path in inputs},
        "tool": tool_identity,
    })


def execute_stage(
    manifest: RunManifest,
    executor: Executor,
    spec: CommandSpec,
    inputs: list[Path],
    expected: list[Path],
    tool_identity: dict[str, Any],
    validator: Callable[[], dict[str, int]] | None = None,
) -> bool:
    signature = _signature(spec, inputs, tool_identity)
    if manifest.completed(spec.stage, signature):
        print(f"[{spec.stage}] safely reused from manifest")
        return True
    existing = manifest.data["stages"].get(spec.stage, {})
    if existing.get("status") == "completed":
        raise RuntimeError(f"Resume refused: output integrity or signature changed for {spec.stage}")
    history = existing.get("attempt_history", [])
    if existing and manifest.retry_failed:
        from pipeline.retry import archive_attempt
        if existing.get("signature") != signature:
            raise ConfigError(f"Native stage signature changed for {spec.stage}; use a new run_id")
        native_run = expected[0].parent.parent if spec.stage in {
            "02_original_evaluation", "05_commercial_evaluation"
        } else None
        paths = [spec.log_path, *([] if native_run else expected)]
        if spec.stage == "03_commercial_search":
            paths = [spec.log_path, expected[0].parent]
        attempt = archive_attempt(manifest.path.parent, spec.stage, existing, paths, native_run=native_run)
        history = [*history, attempt]
        existing["status"] = "archived"
    manifest.start(spec.stage, signature, spec.argv, spec.cwd, spec.log_path)
    if manifest.retry_failed:
        manifest.data["stages"][spec.stage].update(attempt_history=history, attempts=len(history) + 1)
        manifest.save()
    try:
        executor.run(spec)
        _validate_outputs(expected)
        counts = validator() if validator else {}
        manifest.finish(spec.stage, expected, counts)
        return False
    except Exception as exc:
        manifest.fail(spec.stage, str(exc))
        raise


def _write_effective_yaml(path: Path, data: dict[str, Any]) -> None:
    path.write_text(yaml.safe_dump(public_config(data), sort_keys=False), encoding="utf-8")


def print_plan(
    experiment: dict[str, Any], tools: dict[str, Any], experiment_root: Path,
    cpus: int,
) -> None:
    logs = experiment_root / "logs"
    filter_config = Path(experiment["molecular_filters_config"]) if experiment.get("molecular_filters_config") else None
    original_accepted = experiment_root / "01_filtering" / "accepted.csv"
    original_run = "02_original_evaluation"
    original_selected = drug_repurposing.output_directory(experiment_root, original_run) / "selected_candidates.csv"
    specs = [
        molecular_filters.command(tools, "01_filtering", Path(experiment["input_csv"]), original_accepted, filter_config, logs / "01_filtering.log"),
        drug_repurposing.command(tools, experiment, "02_original_evaluation", original_accepted, experiment_root, original_run, logs / "02_original_evaluation.log"),
    ]
    if experiment["commercial_search"]["enabled"]:
        commercial_dir = experiment_root / "03_commercial_search"
        commercial_accepted = experiment_root / "04_commercial_filtering" / "accepted.csv"
        specs.extend([
            commercial_search.command(tools, experiment, original_selected, commercial_dir, cpus, logs / "03_commercial_search.log"),
            molecular_filters.command(tools, "04_commercial_filtering", commercial_dir / "pipeline_input.csv", commercial_accepted, filter_config, logs / "04_commercial_filtering.log"),
            drug_repurposing.command(tools, experiment, "05_commercial_evaluation", commercial_accepted, experiment_root, "05_commercial_evaluation", logs / "05_commercial_evaluation.log"),
        ])
    print(f"Run directory: {experiment_root}")
    print("Dependencies: 01 -> 02" + (" -> 03 -> 04 -> 05 -> final" if len(specs) > 2 else " -> final"))
    executor = Executor(dry_run=True)
    for spec in specs:
        executor.run(spec)


def _finalize(
    manifest: RunManifest,
    summary: dict[str, Any],
    experiment_root: Path,
    status: str,
    outputs: list[Path],
    reason: str | None = None,
) -> None:
    manifest.data["status"] = status
    manifest.data["final_outputs"] = {
        str(path): sha256_file(path) for path in outputs if path.is_file()
    }
    manifest.save()
    summary["status"] = status
    if reason:
        summary["reason"] = reason
    summary["stage_statuses"] = {
        name: record.get("status") for name, record in manifest.data["stages"].items()
    }
    atomic_json(experiment_root / "summary.json", summary)


def run_workflow(
    experiment: dict[str, Any], tools: dict[str, Any], runs_root: Path,
    checked: dict[str, Any], resume: bool, allow_existing: bool = False,
    commercial_placeholders: bool = True, retry_failed: bool = False,
) -> Path:
    experiment_root = (runs_root / experiment["run_id"]).resolve()
    if experiment_root.exists() and not resume and not allow_existing:
        raise RuntimeError(f"Experiment directory already exists: {experiment_root}")
    experiment_root.mkdir(parents=True, exist_ok=True)
    for name in ("logs", "01_filtering", "03_commercial_search", "04_commercial_filtering", "final"):
        (experiment_root / name).mkdir(parents=True, exist_ok=True)
    identity = build_identity(experiment, tools, checked)
    manifest = RunManifest(experiment_root / "manifest.json", identity, resume, retry_failed=retry_failed)
    if not resume:
        _write_effective_yaml(experiment_root / "experiment.yaml", experiment)
        _write_effective_yaml(experiment_root / "effective_tools.yaml", tools)
        atomic_json(
            experiment_root / "effective_scientific_configs.json",
            identity["scientific_configurations"],
        )
    executor = Executor()
    logs = experiment_root / "logs"
    summary: dict[str, Any] = {"run_id": experiment["run_id"], "status": "running", "stages": {}}
    current_stage = "initialization"
    try:
        filter_config = Path(experiment["molecular_filters_config"]) if experiment.get("molecular_filters_config") else None
        original_accepted = experiment_root / "01_filtering" / "accepted.csv"
        current_stage = "01_filtering"
        spec = molecular_filters.command(
            tools, current_stage, Path(experiment["input_csv"]), original_accepted,
            filter_config, logs / f"{current_stage}.log",
        )
        filter_outputs = molecular_filters.outputs(original_accepted)
        execute_stage(
            manifest, executor, spec,
            [Path(experiment["input_csv"])] + ([filter_config] if filter_config else []),
            filter_outputs, checked["tools"]["molecular_filters"],
            lambda: {"accepted": row_count(original_accepted)},
        )
        require_columns(original_accepted, [{"molecule_id", "SMILES"}])
        accepted_count = row_count(original_accepted)
        summary["stages"][current_stage] = {"status": "completed", "accepted": accepted_count}
        final_dir = experiment_root / "final"
        final_original = final_dir / "final_original_candidates.csv"
        final_commercial = final_dir / "final_commercial_candidates.csv"
        final_lineage = final_dir / "final_commercial_lineage.csv"
        if accepted_count == 0:
            manifest.mark("02_original_evaluation", "skipped", "No molecules survived filtering")
            write_empty_candidates(final_original)
            original_files = [final_original]
            if commercial_placeholders:
                write_empty_candidates(final_commercial)
                write_empty_lineage(final_lineage)
                original_files.extend((final_commercial, final_lineage))
            _finalize(
                manifest, summary, experiment_root, "completed_empty",
                original_files,
                "No molecules survived initial filtering",
            )
            return experiment_root

        original_run = "02_original_evaluation"
        current_stage = original_run
        spec = drug_repurposing.command(
            tools, experiment, current_stage, original_accepted, experiment_root,
            original_run, logs / f"{current_stage}.log",
        )
        original_outputs = drug_repurposing.required_outputs(experiment_root, original_run)
        execute_stage(
            manifest, executor, spec, [original_accepted, Path(experiment["receptor_pdbqt"])],
            original_outputs, checked["tools"]["drug_repurposing"],
            lambda: {"selected": row_count(original_outputs[2])},
        )
        validate_selected_candidates(original_outputs[2], original_accepted)
        copy_csv(original_outputs[2], final_original)
        original_count = row_count(original_outputs[2])
        summary["stages"][current_stage] = {"status": "completed", "selected": original_count}
        if not experiment["commercial_search"]["enabled"] or original_count == 0:
            reason = "Commercial search disabled" if not experiment["commercial_search"]["enabled"] else "No original candidates selected"
            manifest.mark("03_commercial_search", "skipped", reason)
            original_files = [final_original]
            if commercial_placeholders:
                write_empty_candidates(final_commercial)
                write_empty_lineage(final_lineage)
                original_files.extend((final_commercial, final_lineage))
            _finalize(
                manifest, summary, experiment_root, "completed",
                original_files, reason,
            )
            return experiment_root

        cache = tools.get("paths", {}).get("commercial_local_cache")
        if cache:
            Path(cache).mkdir(parents=True, exist_ok=True)
        commercial_dir = experiment_root / "03_commercial_search"
        current_stage = "03_commercial_search"
        spec = commercial_search.command(
            tools, experiment, original_outputs[2], commercial_dir,
            checked["commercial_cpus"], logs / f"{current_stage}.log",
        )
        commercial_outputs = commercial_search.required_outputs(commercial_dir)
        execute_stage(
            manifest, executor, spec, [original_outputs[2]], commercial_outputs,
            checked["tools"]["commercial_search"],
            lambda: dict(zip(("relationships", "unique_candidates"), validate_commercial_relationship(*commercial_outputs))),
        )
        relationships, commercial_pool = validate_commercial_relationship(*commercial_outputs)
        summary["stages"][current_stage] = {
            "status": "completed", "relationships": relationships, "unique_candidates": commercial_pool,
        }
        if commercial_pool == 0:
            manifest.mark("04_commercial_filtering", "skipped", "No commercial candidates returned")
            manifest.mark("05_commercial_evaluation", "skipped", "No commercial candidates returned")
            write_empty_candidates(final_commercial)
            write_empty_lineage(final_lineage)
            _finalize(
                manifest, summary, experiment_root, "completed",
                [final_original, final_commercial, final_lineage],
                "Commercial search returned zero candidates",
            )
            return experiment_root

        commercial_accepted = experiment_root / "04_commercial_filtering" / "accepted.csv"
        current_stage = "04_commercial_filtering"
        spec = molecular_filters.command(
            tools, current_stage, commercial_outputs[1], commercial_accepted,
            filter_config, logs / f"{current_stage}.log",
        )
        commercial_filter_outputs = molecular_filters.outputs(commercial_accepted)
        execute_stage(
            manifest, executor, spec,
            [commercial_outputs[1]] + ([filter_config] if filter_config else []),
            commercial_filter_outputs, checked["tools"]["molecular_filters"],
            lambda: {"accepted": row_count(commercial_accepted)},
        )
        require_columns(commercial_accepted, [{"molecule_id", "SMILES"}])
        commercial_accepted_count = row_count(commercial_accepted)
        summary["stages"][current_stage] = {"status": "completed", "accepted": commercial_accepted_count}
        if commercial_accepted_count == 0:
            manifest.mark("05_commercial_evaluation", "skipped", "No commercial molecules survived filtering")
            write_empty_candidates(final_commercial)
            write_empty_lineage(final_lineage)
            _finalize(
                manifest, summary, experiment_root, "completed",
                [final_original, final_commercial, final_lineage],
                "No commercial molecules survived filtering",
            )
            return experiment_root

        commercial_run = "05_commercial_evaluation"
        current_stage = commercial_run
        spec = drug_repurposing.command(
            tools, experiment, current_stage, commercial_accepted, experiment_root,
            commercial_run, logs / f"{current_stage}.log",
        )
        commercial_eval_outputs = drug_repurposing.required_outputs(experiment_root, commercial_run)
        execute_stage(
            manifest, executor, spec, [commercial_accepted, Path(experiment["receptor_pdbqt"])],
            commercial_eval_outputs, checked["tools"]["drug_repurposing"],
            lambda: {"selected": row_count(commercial_eval_outputs[2])},
        )
        validate_selected_candidates(commercial_eval_outputs[2], commercial_accepted)
        copy_csv(commercial_eval_outputs[2], final_commercial)
        lineage_count = build_lineage(
            original_outputs[2], commercial_outputs[0], commercial_eval_outputs[2], final_lineage,
        )
        summary["stages"][current_stage] = {
            "status": "completed", "selected": row_count(commercial_eval_outputs[2])
        }
        summary["final_lineage_relationships"] = lineage_count
        _finalize(
            manifest, summary, experiment_root, "completed",
            [final_original, final_commercial, final_lineage],
        )
        return experiment_root
    except Exception as exc:
        if current_stage not in manifest.data["stages"]:
            manifest.fail(current_stage, str(exc))
        summary.update(
            status="failed", failed_stage=current_stage, error=str(exc),
            stage_statuses={
                name: record.get("status")
                for name, record in manifest.data["stages"].items()
            },
        )
        atomic_json(experiment_root / "summary.json", summary)
        raise
    except KeyboardInterrupt as exc:
        record = manifest.data["stages"].setdefault(current_stage, {})
        record.update({"status": "interrupted", "error": "Interrupted by user"})
        manifest.data["status"] = "interrupted"
        manifest.save()
        summary.update(
            status="interrupted", interrupted_stage=current_stage,
            stage_statuses={
                name: item.get("status")
                for name, item in manifest.data["stages"].items()
            },
        )
        atomic_json(experiment_root / "summary.json", summary)
        raise RuntimeError(f"Workflow interrupted during {current_stage}") from exc


def _prepare_generated_input(
    experiment: dict[str, Any], tools: dict[str, Any], runs_root: Path,
    checked: dict[str, Any], resume: bool,
) -> tuple[Path | None, Path]:
    """Run optional PPO training and multi-checkpoint generation before evaluation."""
    root = (runs_root / experiment["run_id"]).resolve()
    root.mkdir(parents=True, exist_ok=True)
    logs = root / "logs"; logs.mkdir(exist_ok=True)
    cfg = experiment["generation"]
    training_dir = root / "00_training"
    if experiment["start_from"] == "train":
        metadata = training_dir / "checkpoint_rewards.csv"
        training_marker = training_dir / "training_completed.json"
        reuse_training = resume and metadata.is_file() and training_marker.is_file()
        if reuse_training:
            marker = json.loads(training_marker.read_text(encoding="utf-8"))
            if marker.get("checkpoint_rewards_sha256") != sha256_file(metadata):
                raise RuntimeError("Resume refused: training metadata integrity changed")
        if not reuse_training:
            if training_dir.exists():
                raise RuntimeError(
                    "PPO training is incomplete and is not automatically resumable; use a new run_id"
                )
            spec = pockliggpt.training_command(tools, experiment, training_dir, logs / "00_training.log")
            Executor().run(spec)
            if not metadata.is_file():
                raise OutputValidationError(f"Training metadata not produced: {metadata}")
            atomic_json(training_marker, {
                "status": "completed",
                "checkpoint_rewards_sha256": sha256_file(metadata),
            })
        reward_metadata = metadata
        checkpoint_dir = training_dir / "checkpoints"
    else:
        reward_metadata = Path(cfg["reward_metadata"])
        checkpoint_dir = Path(cfg["checkpoint_dir"]) if cfg.get("checkpoint_dir") else None
    if cfg["stop_after"] == "training":
        standalone_identity = {
            "mode": "training", "experiment": public_config(experiment),
            "checkpoint_rewards_sha256": sha256_file(reward_metadata),
            "training_output_directory": str(training_dir),
        }
        atomic_json(root / "manifest.json", {
            "schema_version": 2, "status": "training_completed",
            "identity": standalone_identity, "identity_hash": stable_hash(standalone_identity),
        })
        atomic_json(root / "summary.json", {"run_id": experiment["run_id"], "status": "training_completed", "training_output": str(training_dir)})
        return None, root
    generation_dir = root / "00_generation"
    outputs = pockliggpt.generation_outputs(generation_dir)
    identity_path = root / "generation_identity.json"
    reuse_generation = resume and all(path.is_file() for path in outputs) and identity_path.is_file()
    if reuse_generation:
        recorded = json.loads(identity_path.read_text(encoding="utf-8"))
        if recorded.get("configuration") != public_config(cfg):
            raise RuntimeError("Resume refused: generation configuration changed")
        for path in outputs:
            if recorded.get("outputs", {}).get(str(path)) != sha256_file(path):
                raise RuntimeError("Resume refused: generated output integrity changed")
    if not reuse_generation:
        if generation_dir.exists():
            raise RuntimeError("Incomplete generation artifacts exist; use a new run_id")
        spec = pockliggpt.generation_command(
            tools, experiment, generation_dir, reward_metadata, checkpoint_dir,
            logs / "00_generation.log",
        )
        Executor().run(spec)
        _validate_outputs(outputs)
    atomic_json(identity_path, {
        "reward_metadata": {"path": str(reward_metadata), "sha256": sha256_file(reward_metadata)},
        "outputs": {str(path): sha256_file(path) for path in outputs},
        "configuration": public_config(cfg),
    })
    if cfg["stop_after"] == "generation":
        standalone_identity = {
            "mode": "generation", "experiment": public_config(experiment),
            "generation_identity_sha256": sha256_file(identity_path),
        }
        atomic_json(root / "manifest.json", {
            "schema_version": 2, "status": "generation_completed",
            "identity": standalone_identity, "identity_hash": stable_hash(standalone_identity),
        })
        atomic_json(root / "summary.json", {"run_id": experiment["run_id"], "status": "generation_completed", "generation_output": str(generation_dir)})
        return None, root
    return generation_dir / "generated_unique.csv", root


def _mark_chemist_boundary(experiment_root: Path, lineage: Path | None = None) -> None:
    selected = experiment_root / "final" / "final_original_candidates.csv"
    destination = experiment_root / "final" / "candidates_for_chemist.csv"
    count = write_candidates_for_chemist(selected, destination, lineage)
    summary_path = experiment_root / "summary.json"
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    summary["status"] = "awaiting_chemist_review" if count else "completed_empty_candidates"
    summary["candidates_for_chemist"] = count
    summary["commercial_search_launched"] = False
    atomic_json(summary_path, summary)
    manifest_path = experiment_root / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["status"] = summary["status"]
    manifest.setdefault("final_outputs", {})[str(destination)] = sha256_file(destination)
    atomic_json(manifest_path, manifest)


def run_commercial_mode(
    experiment: dict[str, Any], tools: dict[str, Any], runs_root: Path,
    checked: dict[str, Any], resume: bool, *, retry_failed: bool = False,
) -> Path:
    root = (runs_root / experiment["run_id"]).resolve()
    if root.exists() and not resume:
        raise RuntimeError(f"Experiment directory already exists: {root}")
    for name in ("logs", "00_approved", "03_commercial_search", "04_commercial_filtering", "final"):
        (root / name).mkdir(parents=True, exist_ok=True)
    source_root = Path(experiment["commercial_search"]["source_experiment"])
    source_candidates = source_root / "final" / "candidates_for_chemist.csv"
    if not source_candidates.is_file():
        raise PreflightError(f"Source candidates_for_chemist.csv not found: {source_candidates}")
    source_config_path = source_root / "experiment.yaml"
    if not source_config_path.is_file():
        raise PreflightError(f"Source effective experiment configuration not found: {source_config_path}")
    source_config = yaml.safe_load(source_config_path.read_text(encoding="utf-8")) or {}
    if source_config.get("pocket") != experiment.get("pocket") or source_config.get("evaluation") != experiment.get("evaluation"):
        raise PreflightError("Commercial mode must preserve the source pocket and evaluation configuration")
    for key in ("receptor_pdbqt", "receptor_pdb", "vina_config", "molecular_filters_config"):
        source_value, current_value = source_config.get(key), experiment.get(key)
        source_hash = sha256_file(Path(source_value)) if source_value else None
        current_hash = sha256_file(Path(current_value)) if current_value else None
        if source_hash != current_hash:
            raise PreflightError(f"Commercial mode scientific input differs from source experiment: {key}")
    approved = root / "00_approved" / "approved_candidates.csv"
    approved_count = resolve_approved_molecules(
        Path(experiment["commercial_search"]["approval_csv"]), source_candidates, approved,
    )
    identity = build_identity(experiment, tools, checked)
    identity["source_experiment"] = {
        "path": str(source_root), "candidates_sha256": sha256_file(source_candidates),
        "approval_sha256": sha256_file(Path(experiment["commercial_search"]["approval_csv"])),
    }
    manifest = RunManifest(root / "manifest.json", identity, resume, retry_failed=retry_failed)
    summary = {"run_id": experiment["run_id"], "status": "running", "approved_molecules": approved_count, "stages": {}}
    final_commercial = root / "final" / "final_commercial_candidates.csv"
    final_lineage = root / "final" / "final_commercial_lineage.csv"
    if approved_count == 0:
        write_empty_candidates(final_commercial); write_empty_lineage(final_lineage)
        _finalize(manifest, summary, root, "completed_empty", [approved, final_commercial, final_lineage], "No molecules explicitly approved")
        return root
    logs = root / "logs"; executor = Executor()
    commercial_dir = root / "03_commercial_search"
    spec = commercial_search.command(tools, experiment, approved, commercial_dir, checked["commercial_cpus"], logs / "03_commercial_search.log")
    commercial_outputs = commercial_search.required_outputs(commercial_dir)
    execute_stage(manifest, executor, spec, [approved], commercial_outputs, checked["tools"]["commercial_search"], lambda: dict(zip(("relationships", "unique_candidates"), validate_commercial_relationship(*commercial_outputs))))
    relationships, commercial_pool = validate_commercial_relationship(*commercial_outputs)
    summary["stages"]["03_commercial_search"] = {
        "status": "completed", "relationships": relationships,
        "unique_candidates": commercial_pool,
    }
    if commercial_pool == 0:
        manifest.mark("04_commercial_filtering", "skipped", "No commercial candidates returned")
        manifest.mark("05_commercial_evaluation", "skipped", "No commercial candidates returned")
        write_empty_candidates(final_commercial); write_empty_lineage(final_lineage)
        _finalize(manifest, summary, root, "completed_empty", [approved, final_commercial, final_lineage], "Commercial search returned zero candidates")
        return root
    accepted = root / "04_commercial_filtering" / "accepted.csv"
    filter_config = Path(experiment["molecular_filters_config"]) if experiment.get("molecular_filters_config") else None
    spec = molecular_filters.command(tools, "04_commercial_filtering", commercial_outputs[1], accepted, filter_config, logs / "04_commercial_filtering.log")
    execute_stage(manifest, executor, spec, [commercial_outputs[1]] + ([filter_config] if filter_config else []), molecular_filters.outputs(accepted), checked["tools"]["molecular_filters"], lambda: {"accepted": row_count(accepted)})
    accepted_count = row_count(accepted)
    summary["stages"]["04_commercial_filtering"] = {"status": "completed", "accepted": accepted_count}
    if accepted_count == 0:
        manifest.mark("05_commercial_evaluation", "skipped", "No commercial molecules survived filtering")
        write_empty_candidates(final_commercial); write_empty_lineage(final_lineage)
        _finalize(manifest, summary, root, "completed_empty", [approved, final_commercial, final_lineage], "No commercial molecules survived filtering")
        return root
    commercial_run = "05_commercial_evaluation"
    spec = drug_repurposing.command(tools, experiment, commercial_run, accepted, root, commercial_run, logs / f"{commercial_run}.log")
    eval_outputs = drug_repurposing.required_outputs(root, commercial_run)
    execute_stage(manifest, executor, spec, [accepted, Path(experiment["receptor_pdbqt"])], eval_outputs, checked["tools"]["drug_repurposing"], lambda: {"selected": row_count(eval_outputs[2])})
    validate_selected_candidates(eval_outputs[2], accepted)
    copy_csv(eval_outputs[2], final_commercial)
    lineage_count = build_lineage(approved, commercial_outputs[0], eval_outputs[2], final_lineage)
    summary["final_lineage_relationships"] = lineage_count
    summary["stages"][commercial_run] = {"status": "completed", "selected": row_count(eval_outputs[2])}
    _finalize(manifest, summary, root, "completed", [approved, final_commercial, final_lineage])
    return root


def main() -> int:
    args = parse_args()
    try:
        source = args.config.resolve()
        raw = load_yaml(source)
        if args.retry_failed and (not args.resume or raw.get("schema_version") != 2):
            raise ConfigError("--retry-failed requires --resume and schema_version: 2")
        if "schema_version" in raw:
            from pipeline.config_v2 import load_v2
            from pipeline.workflow_v2 import execute
            if args.tools_config:
                raise ConfigError("Version 2 uses the experiment infrastructure or --infrastructure")
            if args.infrastructure is not None:
                raw["infrastructure"] = str(args.infrastructure.expanduser().resolve())
            config = load_v2(source, raw)
            if args.runs_root:
                config.experiment["output_root"] = str(args.runs_root.expanduser().resolve())
            execute(config, dry_run=args.dry_run, preflight=args.preflight, resume=args.resume, retry_failed=args.retry_failed)
            return 0
        if args.infrastructure is not None:
            raise ConfigError("--infrastructure requires schema_version: 2; legacy experiments use --tools-config")
        if not args.tools_config:
            raise ConfigError("Legacy experiments require --tools-config")
        experiment = load_experiment_config(source)
        tools = load_tools_config(args.tools_config.resolve())
        runs_root = (args.runs_root or Path("runs")).expanduser().resolve()
        if args.dry_run:
            requested_cpus = int(
                experiment["commercial_search"].get(
                    "cpus", tools.get("resources", {}).get("commercial_cpus", 1)
                )
            )
            if not 1 <= requested_cpus <= 64:
                raise PreflightError("Commercial search CPUs must be between 1 and 64")
            mode = experiment["start_from"]
            print(f"Starting mode: {mode}")
            if mode in {"legacy", "evaluate"}:
                dry_experiment = dict(experiment)
                if mode == "evaluate":
                    dry_experiment["commercial_search"] = {**experiment["commercial_search"], "enabled": False}
                print_plan(dry_experiment, tools, runs_root / experiment["run_id"], requested_cpus)
            elif mode in {"train", "generate"}:
                root = runs_root / experiment["run_id"]
                if mode == "train":
                    Executor(dry_run=True).run(pockliggpt.training_command(tools, experiment, root / "00_training", root / "logs/00_training.log"))
                metadata = root / "00_training/checkpoint_rewards.csv" if mode == "train" else Path(experiment["generation"]["reward_metadata"])
                checkpoint_dir = root / "00_training/checkpoints" if mode == "train" else (Path(experiment["generation"]["checkpoint_dir"]) if experiment["generation"].get("checkpoint_dir") else None)
                Executor(dry_run=True).run(pockliggpt.generation_command(tools, experiment, root / "00_generation", metadata, checkpoint_dir, root / "logs/00_generation.log"))
                print("Then: MolecularFilters -> drug-repurposing -> candidates_for_chemist.csv -> stop")
            else:
                print("Approved IDs/rows -> CommercialAnalogSearch -> MolecularFilters -> drug-repurposing")
            return 0
        checked = preflight(experiment, tools, check_environments=True)
        if args.preflight:
            from pipeline.execution import check_imports
            for name in checked["tools"]:
                check_imports(tools, name)
            print(json.dumps({"status": "preflight_ok", **checked}, indent=2))
            return 0
        mode = experiment["start_from"]
        if mode == "commercial":
            result = run_commercial_mode(experiment, tools, runs_root, checked, args.resume)
        elif mode in {"train", "generate"}:
            generated_input, root = _prepare_generated_input(experiment, tools, runs_root, checked, args.resume)
            if generated_input is None:
                print(f"Workflow completed: {root}")
                return 0
            evaluation_experiment = dict(experiment)
            evaluation_experiment["input_csv"] = str(generated_input)
            evaluation_experiment["generation_identity_file"] = str(root / "generation_identity.json")
            evaluation_experiment["commercial_search"] = {**experiment["commercial_search"], "enabled": False}
            checked = dict(checked); checked["input"] = _csv_identity(generated_input)
            result = run_workflow(evaluation_experiment, tools, runs_root, checked, args.resume, allow_existing=True)
            _mark_chemist_boundary(result, result / "00_generation" / "generation_lineage.csv")
        elif mode == "evaluate":
            evaluation_experiment = dict(experiment)
            evaluation_experiment["commercial_search"] = {**experiment["commercial_search"], "enabled": False}
            result = run_workflow(evaluation_experiment, tools, runs_root, checked, args.resume)
            _mark_chemist_boundary(result)
        else:
            result = run_workflow(experiment, tools, runs_root, checked, args.resume)
        print(f"Workflow completed: {result}")
        return 0
    except (ValueError, KeyError, OSError, yaml.YAMLError, PreflightError, StageExecutionError, OutputValidationError, RuntimeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
