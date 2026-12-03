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

from adapters import commercial_search, drug_repurposing, molecular_filters
from pipeline import __version__
from pipeline.config import (
    ConfigError,
    load_experiment_config,
    load_tools_config,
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
    validate_selected_candidates,
)


class PreflightError(RuntimeError):
    """Raised when execution prerequisites are not satisfied."""


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Deterministic drug-discovery workflow")
    parser.add_argument("--config", required=True, type=Path, help="Experiment YAML")
    parser.add_argument("--tools-config", required=True, type=Path, help="Infrastructure YAML")
    parser.add_argument("--runs-root", type=Path, default=Path("runs"))
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="Print the resolved workflow only")
    mode.add_argument("--preflight", action="store_true", help="Validate prerequisites only")
    parser.add_argument("--resume", action="store_true", help="Safely resume a compatible run")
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
    input_identity = _csv_identity(Path(experiment["input_csv"]))
    for key in ("receptor_pdbqt", "receptor_pdb", "molecular_filters_config", "vina_config"):
        value = experiment.get(key)
        if value and not Path(value).is_file():
            raise PreflightError(f"Required file not found ({key}): {value}")
    tool_status: dict[str, Any] = {}
    for name, tool in tools["tools"].items():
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
    commercial_cpus = _commercial_cpus(tools, experiment)
    if experiment["commercial_search"]["enabled"]:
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
    manifest.start(spec.stage, signature, spec.argv, spec.cwd, spec.log_path)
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
    checked: dict[str, Any], resume: bool,
) -> Path:
    experiment_root = (runs_root / experiment["run_id"]).resolve()
    if experiment_root.exists() and not resume:
        raise RuntimeError(f"Experiment directory already exists: {experiment_root}")
    experiment_root.mkdir(parents=True, exist_ok=True)
    for name in ("logs", "01_filtering", "03_commercial_search", "04_commercial_filtering", "final"):
        (experiment_root / name).mkdir(parents=True, exist_ok=True)
    identity = build_identity(experiment, tools, checked)
    manifest = RunManifest(experiment_root / "manifest.json", identity, resume)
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
            write_empty_candidates(final_commercial)
            write_empty_lineage(final_lineage)
            _finalize(
                manifest, summary, experiment_root, "completed_empty",
                [final_original, final_commercial, final_lineage],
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
            write_empty_candidates(final_commercial)
            write_empty_lineage(final_lineage)
            _finalize(
                manifest, summary, experiment_root, "completed",
                [final_original, final_commercial, final_lineage], reason,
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


def main() -> int:
    args = parse_args()
    try:
        experiment = load_experiment_config(args.config.resolve())
        tools = load_tools_config(args.tools_config.resolve())
        runs_root = args.runs_root.expanduser().resolve()
        if args.dry_run:
            requested_cpus = int(
                experiment["commercial_search"].get(
                    "cpus", tools.get("resources", {}).get("commercial_cpus", 1)
                )
            )
            if not 1 <= requested_cpus <= 64:
                raise PreflightError("Commercial search CPUs must be between 1 and 64")
            print_plan(experiment, tools, runs_root / experiment["run_id"], requested_cpus)
            return 0
        checked = preflight(experiment, tools, check_environments=True)
        if args.preflight:
            print(json.dumps({"status": "preflight_ok", **checked}, indent=2))
            return 0
        result = run_workflow(experiment, tools, runs_root, checked, args.resume)
        print(f"Workflow completed: {result}")
        return 0
    except (ConfigError, PreflightError, StageExecutionError, OutputValidationError, RuntimeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
