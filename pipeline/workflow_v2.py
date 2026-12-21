"""Plan and run v2 experiments using native scientific entry points."""

from __future__ import annotations

import csv
from dataclasses import dataclass, replace
import json
import os
import subprocess
from pathlib import Path
import tempfile

import yaml

from adapters import commercial_search, drug_repurposing, molecular_filters, pockliggpt, standalone
from pipeline.config import ConfigError, load_yaml
from pipeline.config_v2 import ExperimentV2, FILTER_SWITCHES, merge, require
from pipeline.execution import Executor, StageExecutionError, check_imports, environment_available, make_spec, python_entrypoint
from pipeline.manifest import RunManifest, git_identity, sha256_file, stable_hash, verify_outputs
from pipeline.retry import archive_attempt, check_retry_order, upgrade_retry_identity, validate_retry_identity
from pipeline.run_lock import LOCK_DIRECTORY, run_lock, resume_identity
from pipeline.reporting import copy_csv, require_columns, row_count, write_empty_candidates, write_empty_lineage

MOLECULES = {"physchem", "tox21", "dock", "boltz2", "admet_ai", "analog_search", "screening"}
COMPOUND = {"screening", "rescreen", "commercial_followup"}
STEP_TOOLS = {
    "generate": ("pockliggpt_generate",),
    "physchem": ("molecular_filters",),
    "tox21": ("molecular_filters",),
    "dock": ("drug_repurposing",),
    "svr": ("drug_repurposing",),
    "boltz2": ("boltz2",),
    "admet_ai": ("admet_ai",),
    "rank": ("drug_repurposing",),
    "analog_search": ("commercial_search",),
    "screening": ("molecular_filters", "drug_repurposing"),
    "rescreen": ("molecular_filters", "drug_repurposing"),
    "commercial_followup": ("molecular_filters", "drug_repurposing", "commercial_search"),
}


@dataclass(frozen=True)
class Step:
    name: str
    source: Path | None
    outputs: tuple[Path, ...]
    dependencies: tuple[str, ...]
    internal_source: bool = False


def plan(config: ExperimentV2) -> list[Step]:
    inputs = config.experiment["inputs"]
    root = config.root
    molecules = Path(inputs["molecules_csv"]) if inputs.get("molecules_csv") else None
    internal_molecules = False
    stages = []
    produced = {}
    for name in config.experiment["steps"]:
        internal = False
        dependencies = list(STEP_TOOLS[name])
        if name in COMPOUND and config.protocol["screening"].get("run_boltz", True):
            dependencies.append("boltz2")
        if name == "analog_search" and "shortlist" in produced:
            source, internal = produced["shortlist"], True
        elif name in MOLECULES:
            source, internal = molecules, internal_molecules
        elif name == "generate":
            source = None
        else:
            field, upstream = {
                "svr": ("vina_results_csv", "dock"),
                "rank": ("evaluation_csv", "screening" if "screening" in produced else "rescreen"),
                "rescreen": ("commercial_pool_csv", "analog_search"),
                "commercial_followup": ("source_experiment", "screening"),
            }[name]
            if inputs.get(field):
                source = Path(inputs[field])
                if name == "commercial_followup" and upstream in produced:
                    raise ConfigError("commercial_followup must use the screening in this run or an external source, not both")
            else:
                source = produced.get(upstream)
                internal = source is not None
        if name != "generate" and source is None:
            raise ConfigError(f"{name} requires an input CSV or a supported preceding step")
        directory = root / name
        screening_output = root / "02_original_evaluation/output"
        outputs = {
            "generate": tuple(pockliggpt.generation_outputs(root / "00_generation")),
            "physchem": tuple(molecular_filters.outputs(directory / "accepted.csv")),
            "tox21": tuple(molecular_filters.outputs(directory / "accepted.csv")),
            "dock": (directory / "output/vina_results.csv",),
            "svr": tuple(directory / name for name in ("svr_scores.csv", "svr_manifest.csv", "svr_predictions.csv")),
            "boltz2": (directory / "output/boltz_only_results.csv", directory / "output/template_validation.json"),
            "admet_ai": (),
            "rank": (directory / "selected_candidates.csv",),
            "analog_search": tuple(commercial_search.required_outputs(directory)),
            "screening": (root / "final/candidates_for_chemist.csv", root / "final/final_original_candidates.csv"),
            "rescreen": (root / "final/candidates_for_chemist.csv", root / "final/final_original_candidates.csv"),
            "commercial_followup": tuple(root / "final" / file for file in (
                "final_commercial_candidates.csv", "final_commercial_lineage.csv"
            )),
        }[name]
        stages.append(Step(name, source, outputs, tuple(dependencies), internal))
        if name == "generate":
            molecules, internal_molecules = root / "00_generation/generated_unique.csv", True
        elif name in {"physchem", "tox21"}:
            molecules, internal_molecules = outputs[0], True
        if name in {"screening", "rescreen"}:
            produced[name] = screening_output / "final_results.csv"
            produced["shortlist"] = outputs[1]
            if name == "screening":
                produced["review"] = root
        elif name == "rank":
            produced["shortlist"] = outputs[0]
        elif name == "analog_search":
            produced[name] = outputs[1]
        elif name == "dock":
            produced[name] = outputs[0]
        if name == "commercial_followup" and internal:
            stages[-1] = Step(name, produced["review"], outputs, tuple(dependencies), True)
    if "commercial_followup" in config.experiment["steps"]:
        require(inputs, ("approval_csv",), "commercial_followup inputs")
    return stages


def file_at(value: str | Path | None, label: str) -> Path:
    if not value or not Path(value).is_file():
        raise ConfigError(f"Missing {label}: {value or 'not configured'}")
    return Path(value)


def probe(config: ExperimentV2, name: str, *, bridge: bool = False) -> dict:
    tool = config.tools["tools"].get(name, {})
    require(tool, ("repository", "entrypoint"), f"tools.{name}")
    repository = Path(tool["repository"])
    if not repository.is_dir():
        raise ConfigError(f"Repository not found for {name}: {repository}")
    if not (tool.get("environment") or tool.get("executable")):
        raise ConfigError(f"tools.{name} requires environment or executable")
    if python_entrypoint(tool) and not bridge:
        file_at(repository / tool["entrypoint"], f"{name} entrypoint")
    available, message = environment_available(config.tools, name)
    if not available:
        raise ConfigError(f"Tool {name} unavailable: {message}")
    identity = git_identity(repository)
    entrypoint = repository / tool["entrypoint"]
    if python_entrypoint(tool) and entrypoint.is_file():
        identity["entrypoint_sha256"] = sha256_file(entrypoint)
    if name == "boltz2" and tool.get("environment_variables", {}).get("BOLTZ_EXPECTED_VERSION"):
        runtime_script = file_at(repository / "src/repurposing_pipeline/boltz_runtime.py", "Boltz runtime probe")
        spec = make_spec(name, config.tools, name, [], Path(os.devnull))
        result = subprocess.run([*spec.argv[:-1], "-I", str(runtime_script)], cwd=repository,
                                env={**os.environ, **spec.env}, capture_output=True, text=True, timeout=60)
        if result.returncode:
            raise ConfigError(f"Boltz runtime validation failed: {result.stderr.strip() or result.stdout.strip()}")
        identity["runtime"] = json.loads(result.stdout)
        print(f"[boltz2] runtime={identity['runtime']}")
    return identity


def preparation(config: ExperimentV2, *, docking: bool) -> tuple[Path | None, Path | None, bool]:
    target = config.target
    pdb = file_at(target["receptor_pdb"], "target PDB") if target.get("receptor_pdb") else None
    if target.get("receptor_pdbqt"):
        return pdb, file_at(target["receptor_pdbqt"], "prepared receptor"), False
    if not pdb:
        raise ConfigError("Supply receptor_pdb or receptor_pdbqt")
    candidates = (pdb.with_suffix(".pdbqt"), pdb.with_name(f"{pdb.stem}_prepared.pdbqt"))
    found = [candidate for candidate in candidates if candidate.is_file()]
    if len(found) > 1:
        raise ConfigError("Multiple prepared receptor candidates; specify target.receptor_pdbqt")
    if found:
        return pdb, found[0], False
    return pdb, None, docking


def generation_config(config: ExperimentV2) -> tuple[dict, list[Path]]:
    assets = config.target["pockliggpt"]
    options = config.protocol["generation"]
    if assets.get("compatible_target") != config.target["id"]:
        raise ConfigError("Declare target.pockliggpt.compatible_target with the verified target ID")
    require(assets, ("pocket_str_path", "pocket_emb_path", "base_checkpoint", "reward_metadata"), "target.pockliggpt")
    files = [file_at(assets[key], f"generation {key}") for key in (
        "pocket_str_path", "pocket_emb_path", "base_checkpoint", "reward_metadata",
    )]
    inference = file_at(options.get("inference_config"), "generation inference YAML")
    files.append(inference)
    require_columns(files[3], [{"epoch", "reward", "checkpoint_path"}])
    with files[3].open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    if not rows:
        raise ConfigError("Generation metadata has no checkpoints")
    for row in rows:
        base = Path(assets.get("checkpoint_dir") or files[3].parent)
        files.append(file_at(base / row["checkpoint_path"], "PPO checkpoint listed in reward metadata"))
    native = load_yaml(inference)
    repository = Path(config.tools["tools"]["pockliggpt_generate"]["repository"])
    files.append(file_at(repository / native.get("tokenizer", {}).get("meta_path", ""), "PockLigGPT tokenizer"))
    seeds = assets.get("seed_smiles_csv") or native.get("data", {}).get("seed_smiles_csv") or native.get("data", {}).get("smiles_csv")
    if not seeds:
        raise ConfigError("PockLigGPT inference configuration requires a seed SMILES CSV")
    files.append(file_at(repository / seeds, "PockLigGPT seed SMILES CSV"))
    generation = merge({
        "seed": 42, "strict_checkpoint_integrity": False,
        "checkpoint_selection": {"strategy": "best_per_window", "num_checkpoints": 5},
        "allocation": {"strategy": "reward_weighted", "reward_exponent": 2.0},
    }, options)
    generation.update(assets, total_molecules=config.experiment.get("generation", {}).get("total_molecules", 10000),
                      device=config.tools["resources"].get("pockliggpt_device", "auto"))
    return {"generation": generation}, files


def filter_settings(config: ExperimentV2, stage: str) -> tuple[dict, list[Path]]:
    root = Path(config.tools["tools"]["molecular_filters"]["repository"])
    default = file_at(root / "config.yaml", "MolecularFilters defaults")
    options = config.protocol["molecular_filters"]
    profile = file_at(options.get("native_config", default), "filter YAML")
    override = load_yaml(profile)
    native = merge(load_yaml(default), override)
    if stage in {"physchem", "tox21"}:
        disabled = ("docking", "toxicity", "chemist") if stage == "physchem" else (
            key for key in FILTER_SWITCHES if key not in {"validation", "toxicity"}
        )
        native["filters"].update(dict.fromkeys(disabled, False))
        if stage == "tox21":
            native["filters"]["toxicity"] = True
        native["filters"].update(options.get(f"{stage}_switches", {}))
    native = merge(native, {key: options[key] for key in ("thresholds", "inference", "device") if key in options})
    logp = native.get("thresholds", {}).get("logp", {})
    if logp.get("minimum", -float("inf")) > logp.get("maximum", float("inf")):
        raise ConfigError("MolecularFilters logp minimum exceeds its maximum")
    dependencies = [default, profile]
    for field in ("toxicity", "chemist"):
        model = Path(native["models"][field]).expanduser()
        if not model.is_absolute():
            candidate = profile.parent / model
            model = candidate if candidate.is_file() else root / model
        if native["filters"][field]:
            dependencies.append(file_at(model, f"{field} model"))
        native["models"][field] = str(model.resolve())
    return native, dependencies


def vina_settings(config: ExperimentV2, step: Step) -> tuple[dict, list[Path]]:
    isolated = step.name == "dock"
    section = "docking" if isolated else "screening"
    options = config.protocol[section]
    key = "native_config" if isolated else "vina_config"
    path = file_at(options.get(key), f"{section}.{key}")
    native = json.loads(path.read_text())
    if not isinstance(native, dict):
        raise ConfigError(f"Vina JSON requires a mapping: {path}")
    native.update(options.get("settings", {}))
    if step.name != "svr" and native.get("run_vina", True) is not True:
        raise ConfigError(f"{step.name} requires run_vina=true in the native JSON")
    boltz = config.protocol.get("boltz", {})
    if step.name in COMPOUND and "max_molecules" in boltz:
        native["boltz_max_molecules"] = boltz["max_molecules"]
    resources = config.tools["resources"]
    for source, dest in (
        ("vina_processes", "num_processors"), ("vina_cpu_per_job", "vina_cpu_per_job"),
        ("boltz_num_gpus", "boltz_num_gpus"), ("boltz_gpu_ids", "boltz_gpu_ids"),
        ("boltz_min_gpu_memory_mb", "boltz_min_gpu_memory_mb"),
    ):
        if source in resources:
            native[dest] = resources[source]
    if "msa_server_url" in config.protocol.get("boltz", {}):
        native["boltz_msa_server_url"] = config.protocol["boltz"]["msa_server_url"]
    dependencies = [path]
    if isolated:
        native["affinity"] = {"enabled": False}
        return native, dependencies
    affinity = native.get("affinity", {})
    if not isinstance(affinity, dict) or type(affinity.get("enabled")) is not bool:
        raise ConfigError("Declare affinity.enabled explicitly in the native screening JSON")
    target_models = config.target.get("svr", {})
    if step.name == "svr" and not affinity.get("enabled"):
        raise ConfigError("SVR requires affinity.enabled in the native JSON")
    if target_models and not affinity.get("enabled"):
        raise ConfigError("Target-specific SVR assets require affinity.enabled")
    if not affinity.get("enabled"):
        return native, dependencies
    allowlist = options.get("svr_targets", [])
    target_id = config.target.get("id")
    if options.get("svr_scope", "target") != "general" and target_id not in allowlist and not target_models:
        raise ConfigError(
            f"The SVR model is not registered for target {target_id or '(missing target)'}. "
            "Use screening.svr_scope: general for a verified global model, or configure target.svr."
        )
    if target_models:
        require(target_models, ("svr_model", "svr_meta"), "target.svr")
    if step.name == "svr" and not step.internal_source and (target_models or allowlist):
        if config.experiment["inputs"].get("poses_target") != target_id:
            raise ConfigError(f"Set inputs.poses_target to {target_id} for previously verified poses of this target")
    require(affinity, ("project_dir", "script", "model"), "Vina JSON affinity")
    project = Path(affinity["project_dir"]).expanduser()
    if not project.is_absolute():
        project = path.parent / project
    affinity["project_dir"] = str(project.resolve())
    script = Path(affinity["script"]).expanduser()
    affinity["script"] = str(file_at(project / script, "SVR predictor").resolve())
    dependencies.append(Path(affinity["script"]))
    affinity.update(target_models)
    if affinity["model"] == "svr_fp_pose":
        artifacts = {
            "svr_model": "checkpoints/svr_affinity_fp_pose_model.joblib",
            "svr_meta": "checkpoints/svr_affinity_fp_pose_metadata.json",
        }
    elif affinity["model"] == "dimenet" and not target_models:
        artifacts = {"dimenet_model": "checkpoints/dimenet_model.pt"}
        dependencies.append(file_at(config.target.get("receptor_pdb"), "DimeNet receptor PDB"))
        if config.target.get("chain", "A") != "A" and step.name in COMPOUND:
            raise ConfigError("DimeNet with non-A chains requires a reviewed receptor supplied as chain A")
        affinity["protein_pdb"] = config.target["receptor_pdb"]
    else:
        raise ConfigError(f"Unsupported affinity model configuration: {affinity['model']}")
    for key, default in artifacts.items():
        dependency = file_at(project / affinity.get(key, default), key).resolve()
        affinity[key] = str(dependency)
        dependencies.append(dependency)
    return native, dependencies


def source_files(config: ExperimentV2, step: Step) -> list[Path]:
    if not step.source or step.internal_source or step.name == "commercial_followup":
        return []
    source = file_at(step.source, f"{step.name} input")
    if step.name in {"screening", "rescreen", "physchem", "tox21"}:
        require_columns(source, [{"SMILES"}, {"smiles"}])
    elif step.name in {"dock", "boltz2"}:
        require_columns(source, [{"SMILES"}, {"smiles"}])
    elif step.name == "admet_ai":
        require_columns(source, [{config.protocol.get("admet_ai", {}).get("smiles_column", "SMILES")}])
    elif step.name == "rank":
        fields = {"molecule_id", "status"}
        for prefix in [f"{name}_" for name in config.experiment["inputs"].get("rank_targets", [])] or [""]:
            fields.update(prefix + key for key in (
                "boltz_status", "boltz_affinity_pred_value", "boltz_affinity_probability_binary"
            ))
        require_columns(source, [fields])
    elif step.name == "svr":
        require_columns(source, [{"molecule_id", "docking_status", "vina_ligand_pdbqt", "vina_pose_pdbqt"}])
        with source.open(newline="", encoding="utf-8-sig") as handle:
            poses = [file_at(source.parent / row[key], f"{key} for {row['molecule_id']}")
                     for row in csv.DictReader(handle) if row["docking_status"] == "completed"
                     for key in ("vina_ligand_pdbqt", "vina_pose_pdbqt")]
        return [source, *poses]
    return [source]


def search_dependencies(config: ExperimentV2) -> tuple[dict, list[Path]]:
    root_value = config.tools["paths"].get("commercial_index_root")
    root = Path(root_value) if root_value else None
    metadata = sorted(root.rglob("metadata.json")) if root and root.is_dir() else []
    if not metadata:
        raise ConfigError(f"Commercial index metadata not found under {root_value}")
    dependencies = metadata + sorted(root.rglob("integrity.json")) + sorted(root.rglob("manifest.json"))
    values = merge({"providers": ["enamine"], "mode": "topk", "top_k": 20, "threshold": 0.5,
                    "chunk_size": 100000}, config.protocol.get("commercial_search", {}))
    values["cpus"] = config.tools["resources"].get("commercial_cpus", 1)
    return values, dependencies


def target_command(config: ExperimentV2, root: Path, original: Path | None, prepared: Path | None,
                   *, docking: bool, screening: bool, direct: bool, tool: str):
    target = config.target
    output = root / "target"
    arguments = [
        "--chain", target["chain"], "--center=" + ",".join(map(str, target["pocket"]["center"])),
        "--report", str(output / "validation.json"),
    ]
    if original:
        arguments += ["--original", str(original)]
    if prepared:
        arguments += ["--prepared", str(prepared)]
    if docking:
        arguments.append("--docking")
    if screening:
        arguments += ["--screening", "--screening-pdb", str(output / "screening_chain_A.pdb")]
    if direct:
        arguments += ["--template-output", str(output / "affinity.yaml")]
        if target["boltz"].get("template"):
            arguments += ["--template", target["boltz"]["template"]]
    return standalone.bridge(config.tools, "validate_target", "target", arguments,
                             root / "logs/target_validation.log", tool=tool)


def prepare_target(config: ExperimentV2, steps: list[Step], root: Path, *, preflight: bool) -> dict:
    names = {step.name for step in steps}
    docking = bool(names & (COMPOUND | {"dock"}))
    direct = "boltz2" in names
    screening = bool(names & COMPOUND) and config.protocol["screening"].get("run_boltz", True)
    if not (docking or direct):
        return {}
    boltz = config.protocol.get("boltz", {})
    original, prepared, build = preparation(config, docking=docking)
    dependencies = [path for path in (original, prepared) if path]
    if direct and config.target["boltz"].get("template"):
        dependencies.append(file_at(config.target["boltz"]["template"], "Boltz target template"))
    if (screening or direct) and boltz.get("msa_mode", "auto") == "local":
        msa_path = config.target["boltz"].get("msa_path")
        if not msa_path or not Path(msa_path).exists():
            raise ConfigError("Local MSA mode requires target.boltz.msa_path")
        msa = Path(msa_path)
        dependencies.extend([msa] if msa.is_file() else sorted(msa.rglob("*.a3m")))
    if build:
        probe(config, "receptor_prepare")
    directory = root / "target"
    directory.mkdir(parents=True, exist_ok=True)
    identity = {
        "target": config.target, "docking": docking, "direct": direct, "screening": screening,
        "inputs": {str(path): sha256_file(path) for path in dependencies},
        "preparer": config.tools["tools"].get("receptor_prepare") if build else None,
    }
    receipt = directory / "prepared.json"
    if receipt.is_file():
        record = json.loads(receipt.read_text())
        if record["identity"] != identity or not verify_outputs(record["files"]):
            raise ConfigError("Target preparation or validation artifacts changed; use a new run_id")
        return record["assets"]
    tool = "drug_repurposing" if docking else "boltz2"
    executor = Executor()

    def validate(spec) -> None:
        try:
            executor.run(spec)
        except StageExecutionError as exc:
            detail = spec.log_path.read_text()[-2000:].strip()
            raise ConfigError(f"Target validation failed: {detail}") from exc

    if build:
        validate(target_command(config, root, original, None, docking=docking, screening=False,
                                    direct=False, tool=tool))
        if preflight:
            print("Receptor PDB validated; Meeko preparation and PDBQT validation will run during execution")
            return {}
        if (directory / "receptor.pdbqt").exists():
            raise ConfigError("Uncommitted receptor preparation found; use a new run_id")
        spec = make_spec("prepare_receptor", config.tools, "receptor_prepare", [
            "--read_pdb", str(original), "--write_pdbqt", str(directory / "receptor.pdbqt"),
        ], root / "logs/receptor_prepare.log")
        try:
            executor.run(spec)
        except StageExecutionError as exc:
            raise ConfigError(f"Meeko could not prepare {original}; review structural choices or provide "
                              f"receptor_pdbqt. See {spec.log_path}") from exc
        prepared = file_at(directory / "receptor.pdbqt", "Meeko prepared receptor")
    validate(target_command(config, root, original, prepared, docking=docking, screening=screening,
                                direct=direct, tool=tool))
    assets = {
        "receptor_pdbqt": str(prepared or original),
        "receptor_pdb": str(directory / "screening_chain_A.pdb") if screening and config.target["chain"] != "A"
        else str(original) if original else None,
    }
    hashes = {str(path): sha256_file(path) for path in directory.iterdir() if path.is_file()}
    if not preflight:
        from pipeline.manifest import atomic_json
        atomic_json(receipt, {"identity": identity, "files": hashes, "assets": assets})
    return assets


def compound_config(config: ExperimentV2, assets: dict, stage: Step, effective: Path, search: dict) -> dict:
    options = config.protocol.get("boltz", {})
    evaluation = {
        "run_boltz": config.protocol["screening"].get("run_boltz", True),
        "boltz_environment": config.tools["tools"].get("boltz2", {}).get("environment", "boltz2"),
        "boltz_msa_mode": options.get("msa_mode", "auto"),
        "boltz_max_molecules": options.get("max_molecules"),
    }
    executable = config.tools["tools"].get("boltz2", {}).get("executable")
    if executable:
        evaluation["boltz_python_executable"] = executable
    if options.get("vina_quantile") is not None:
        evaluation["boltz_vina_quantile"] = options["vina_quantile"]
    if config.target.get("boltz", {}).get("msa_path"):
        evaluation["boltz_msa_path"] = config.target["boltz"]["msa_path"]
    commercial = stage.name == "commercial_followup"
    return {
        "run_id": "commercial_followup" if commercial else config.experiment["run_id"],
        "start_from": "commercial" if commercial else "evaluate",
        "input_csv": str(stage.source) if not commercial else None,
        **assets, "pocket": config.target["pocket"], "evaluation": evaluation,
        "vina_config": str(effective / "screening.json"),
        "molecular_filters_config": str(effective / "screening_filters.yaml"),
        "commercial_search": {
            **search, "enabled": commercial,
            **({"source_experiment": str(stage.source), "approval_csv": config.experiment["inputs"]["approval_csv"]}
               if commercial else {}),
        },
    }


def commands(config: ExperimentV2, stage: Step, assets: dict, effective: Path, settings: dict):
    root, source = config.root, stage.source
    tools, protocol = config.tools, config.protocol
    name = stage.name
    logs = root / "logs"
    if name == "generate":
        generation = settings["generation"]
        yield pockliggpt.generation_command(
            tools, generation, root / "00_generation", Path(generation["generation"]["reward_metadata"]),
            Path(generation["generation"]["checkpoint_dir"]) if generation["generation"].get("checkpoint_dir") else None,
            logs / "generate.log",
        )
    elif name in {"physchem", "tox21"}:
        yield molecular_filters.command(tools, name, source, stage.outputs[0],
                                        effective / f"{name}.yaml", logs / f"{name}.log")
    elif name == "dock":
        exp = {**assets, "pocket": config.target["pocket"], "evaluation": {"run_boltz": False},
               "vina_config": str(effective / "dock.json")}
        yield drug_repurposing.command(tools, exp, name, source, root, name, logs / "dock.log")
    elif name == "svr":
        args = ["--input", str(source), "--output", str(root / "svr"), "--config", str(effective / "svr.json")]
        if config.target.get("receptor_pdb"):
            args += ["--protein-pdb", config.target["receptor_pdb"]]
        yield standalone.bridge(tools, name, name, args, logs / "svr.log")
    elif name == "boltz2":
        yield standalone.boltz(tools, source, Path(assets["receptor_pdbqt"]), root / "target/affinity.yaml",
                               config.target, protocol.get("boltz", {}), root)
    elif name == "admet_ai":
        yield standalone.admet(tools, source, protocol.get("admet_ai", {}), root)
    elif name == "rank":
        args = ["--input", str(source), "--output", str(stage.outputs[0])]
        for target in config.experiment["inputs"].get("rank_targets", []):
            args += ["--rank-target", target]
        yield standalone.bridge(tools, name, name, args, logs / "rank.log")
    elif name == "analog_search":
        search = settings["search"]
        yield commercial_search.command(tools, {"commercial_search": search}, source, root / name,
                                        search["cpus"], logs / "analog_search.log")
    else:
        exp = compound_config(config, assets, stage, effective, settings.get("search", {}))
        work = root / name if name == "commercial_followup" else root
        folder = "04_commercial_filtering" if name == "commercial_followup" else "01_filtering"
        accepted = work / folder / "accepted.csv"
        if name == "commercial_followup":
            yield commercial_search.command(tools, exp, work / "00_approved/approved_candidates.csv",
                                            work / "03_commercial_search", exp["commercial_search"]["cpus"],
                                            work / "logs/03_commercial_search.log")
            source = work / "03_commercial_search/pipeline_input.csv"
        yield molecular_filters.command(tools, folder, source, accepted,
                                        Path(exp["molecular_filters_config"]), work / f"logs/{folder}.log")
        native = "05_commercial_evaluation" if name == "commercial_followup" else "02_original_evaluation"
        yield drug_repurposing.command(tools, exp, native, accepted, work, native, work / f"logs/{native}.log")


def dry_settings(config: ExperimentV2, stage: Step) -> dict:
    if stage.name == "generate":
        assets = config.target["pockliggpt"]
        require(assets, ("pocket_str_path", "pocket_emb_path", "reward_metadata"), "target.pockliggpt")
        generation = merge({
            "seed": 42, "inference_config": config.root / "missing_inference.yaml",
            "checkpoint_selection": {"strategy": "best_per_window", "num_checkpoints": 5},
            "allocation": {"strategy": "reward_weighted", "reward_exponent": 2.0},
        }, config.protocol["generation"])
        generation.update(assets, total_molecules=config.experiment.get("generation", {}).get("total_molecules", 10000),
                          device=config.tools["resources"].get("pockliggpt_device", "auto"))
        return {"generation": {"generation": generation}}
    search = merge({"providers": ["enamine"], "mode": "topk", "top_k": 20, "threshold": 0.5,
                    "chunk_size": 100000}, config.protocol.get("commercial_search", {}))
    search["cpus"] = config.tools["resources"].get("commercial_cpus", 1)
    return {"search": search}


def prepare_settings(config: ExperimentV2, stage: Step, *, import_checks: bool = False) -> tuple[dict, dict[str, dict], list[Path]]:
    name = stage.name
    identities = {
        tool: probe(config, tool, bridge=(name in {"rank", "svr"})) for tool in stage.dependencies
    }
    settings = {}
    files = source_files(config, stage)
    if name == "generate":
        settings["generation"], inputs = generation_config(config)
        files.extend(inputs)
    if name in COMPOUND | {"physchem", "tox21"}:
        settings["filters"], inputs = filter_settings(config, name)
        files.extend(inputs)
    if name in COMPOUND | {"dock", "svr"}:
        settings["vina"], inputs = vina_settings(config, stage)
        files.extend(inputs)
        affinity = settings["vina"].get("affinity", {})
        if affinity.get("enabled"):
            if import_checks and affinity.get("model") == "svr_fp_pose":
                scope = "target-specific" if config.target.get("svr") else config.protocol["screening"].get("svr_scope", "target")
                print(f"[svr] scope={scope} target={config.target.get('id', '(poses only)')}")
                print(f"[svr] model={affinity['svr_model']} metadata={affinity['svr_meta']}")
            from pipeline.execution import named_environment_available
            for env in sorted({affinity.get("conda_env"), affinity.get("obabel_conda_env")} - {None, ""}):
                available, detail = named_environment_available(config.tools, env)
                if not available:
                    raise ConfigError(f"SVR environment {env} unavailable: {detail}")
    if name in {"analog_search", "commercial_followup"}:
        from run_pipeline import _commercial_cpus
        settings["search"], inputs = search_dependencies(config)
        _commercial_cpus(config.tools, {"commercial_search": settings["search"]})
        files.extend(inputs)
    if name == "commercial_followup":
        file_at(stage.source / "experiment.yaml", "source experiment configuration")
        file_at(stage.source / "final/candidates_for_chemist.csv", "source review candidates")
        files.extend((stage.source / "experiment.yaml", stage.source / "final/candidates_for_chemist.csv"))
        files.append(file_at(config.experiment["inputs"]["approval_csv"], "approval CSV"))
    if import_checks:
        for tool in stage.dependencies:
            check_imports(config.tools, tool, stage=name,
                          toxicity=bool(settings.get("filters", {}).get("filters", {}).get("toxicity")))
            if tool == "boltz2" and "runtime" in identities[tool]:
                spec = make_spec(tool, config.tools, tool, [], Path(os.devnull))
                result = subprocess.run([*spec.argv[:-1], "-I", "-m", "boltz.main", "predict", "--help"],
                                        cwd=spec.cwd, env={**os.environ, **spec.env},
                                        capture_output=True, text=True, timeout=120)
                if result.returncode or "--out_dir" not in result.stdout:
                    raise ConfigError(f"Boltz CLI preflight failed: {result.stderr.strip() or result.stdout.strip()}")
    return settings, identities, files


def write_effective(effective: Path, stage: Step, settings: dict) -> None:
    def write(path: Path, contents: str) -> None:
        if path.is_file():
            if path.read_text() != contents:
                raise ConfigError(f"Effective configuration changed: {path}; use a new run_id")
        else:
            path.write_text(contents)

    effective.mkdir(parents=True, exist_ok=True)
    name = stage.name
    if "filters" in settings:
        filename = "screening_filters.yaml" if name in COMPOUND else f"{name}.yaml"
        write(effective / filename, yaml.safe_dump(settings["filters"], sort_keys=False))
    if "vina" in settings:
        filename = "screening.json" if name in COMPOUND else f"{name}.json"
        write(effective / filename, json.dumps(settings["vina"], indent=2) + "\n")


def normalize_molecule_csv(stage: Step, effective: Path) -> Step:
    """Adapt the lower-case native CSV header to MolecularFilters, preserving values."""
    if stage.name not in {"physchem", "tox21", "screening", "rescreen"}:
        return stage
    headers = require_columns(stage.source, [{"SMILES"}, {"smiles"}])
    if "SMILES" in headers and "smiles" not in headers:
        return stage
    destination = effective / f"{stage.name}_input.csv"
    with stage.source.open(newline="", encoding="utf-8-sig") as source:
        reader = csv.DictReader(source)
        fields = ["SMILES" if name == "smiles" else name for name in headers if name != "SMILES"]
        with destination.open("w", newline="", encoding="utf-8") as output:
            writer = csv.DictWriter(output, fields)
            writer.writeheader()
            for row in reader:
                smiles = row.pop("smiles")
                if "SMILES" in row and row["SMILES"] != smiles:
                    raise ConfigError("SMILES and smiles columns disagree; provide one unambiguous column")
                writer.writerow({**row, "SMILES": smiles})
    return replace(stage, source=destination)


def artifact_hashes(paths: list[Path], *, metadata: set[Path] | None = None) -> dict:
    result = {}
    for path in dict.fromkeys(paths):
        if metadata and path in metadata:
            stat = path.stat()
            result[str(path)] = {"size": stat.st_size, "mtime_ns": stat.st_mtime_ns}
        else:
            result[str(path)] = sha256_file(path)
    return result


def native_artifacts(root: Path) -> list[Path]:
    manifest = root / "manifest.json"
    data = json.loads(manifest.read_text())
    additional = [Path(path) for record in data["stages"].values()
                  for path in record.get("output_hashes", {})]
    for name in ("summary.json", "experiment.yaml", "effective_tools.yaml", "effective_scientific_configs.json"):
        if (root / name).is_file():
            additional.append(root / name)
    return [manifest, *additional]


def perform(config: ExperimentV2, stage: Step, assets: dict, effective: Path, settings: dict,
            tools: dict, *, retry_failed: bool = False) -> list[Path]:
    import run_pipeline as legacy

    root, name = config.root, stage.name
    results = list(stage.outputs)
    if name in COMPOUND:
        exp = compound_config(config, assets, stage, effective, settings.get("search", {}))
        if name == "commercial_followup":
            source_root = stage.source
            candidates = source_root / "final/candidates_for_chemist.csv"
            approval = Path(exp["commercial_search"]["approval_csv"])
            tmp = root / "commercial_followup"
            checked = {"input": {"path": str(approval), "sha256": sha256_file(approval)},
                       "tools": tools, "commercial_cpus": settings["search"]["cpus"]}
            # Verify immutable artifacts when the source is a v2 screening.
            source_manifest = source_root / "workflow.json"
            if source_manifest.is_file():
                record = json.loads(source_manifest.read_text())["stages"].get("screening")
                if not record or record["status"] != "completed" or not verify_outputs(record["output_hashes"]):
                    raise ConfigError("Source screening artifacts are missing or changed")
                for name in ("molecular_filters", "drug_repurposing", "boltz2"):
                    if record.get("tools", {}).get(name) != tools.get(name):
                        raise ConfigError(f"Commercial screening tool revision differs from source: {name}")
                expected = record.get("scientific")
                if expected and expected != scientific_files(exp):
                    raise ConfigError("Commercial screening scientific assets differ from the source run")
            else:
                # The native pathway still verifies file content and pocket/evaluation fields.
                require_columns(candidates, [{"molecule_id"}])
            legacy.run_commercial_mode(exp, config.tools, root, checked, (tmp / "manifest.json").is_file(),
                                       retry_failed=retry_failed)
            for output in results:
                copy_csv(tmp / "final" / output.name, output)
            results.extend(native_artifacts(tmp))
        else:
            if stage.internal_source and (root / "00_generation/generation_lineage.csv").is_file():
                exp["generation_identity_file"] = str(root / "effective/workflow_identity.json")
            checked = {"input": legacy._csv_identity(stage.source), "tools": tools, "commercial_cpus": 0}
            native_resume = (root / "manifest.json").is_file()
            legacy.run_workflow(
                exp, config.tools, root.parent, checked, native_resume,
                allow_existing=True, commercial_placeholders=False, retry_failed=retry_failed,
            )
            generated = root / "00_generation/generation_lineage.csv"
            legacy._mark_chemist_boundary(root, generated if generated.is_file() else None)
            results.extend(native_artifacts(root))
    else:
        for spec in commands(config, stage, assets, effective, settings):
            Executor().run(spec)
        if name == "admet_ai":
            expected = ("predictions.csv", "predictions_admet_only.csv", "invalid_smiles.csv", "summary.json")
            subdirs = [path for path in (root / name).iterdir() if path.is_dir()]
            if len(subdirs) != 1:
                raise ConfigError("Expected exactly one native ADMET-AI output directory")
            results = [subdirs[0] / filename for filename in expected]
    return [file_at(output, f"{name} result") for output in dict.fromkeys(results)]


def scientific_files(exp: dict) -> dict:
    return {key: sha256_file(Path(exp[key])) if exp.get(key) else None for key in (
        "receptor_pdbqt", "receptor_pdb", "vina_config", "molecular_filters_config"
    )}


def execute(config: ExperimentV2, *, dry_run: bool, preflight: bool, resume: bool, retry_failed: bool = False) -> None:
    from pipeline.manifest import atomic_json

    stages = plan(config)
    root = config.root
    effective = root / "effective"
    if dry_run:
        target = config.target
        original = Path(target["receptor_pdb"]) if target.get("receptor_pdb") else None
        receptor = target.get("receptor_pdbqt")
        names = {stage.name for stage in stages}
        docking = bool(names & (COMPOUND | {"dock"}))
        if not receptor and original and (docking or "boltz2" in names):
            candidates = [p for p in (original.with_suffix(".pdbqt"),
                          original.with_name(f"{original.stem}_prepared.pdbqt")) if p.is_file()]
            if len(candidates) > 1:
                raise ConfigError("Multiple prepared receptor candidates; specify target.receptor_pdbqt")
            if candidates:
                receptor = str(candidates[0])
            elif docking:
                tool = config.tools["tools"].get("receptor_prepare", {})
                require(tool, ("repository", "entrypoint"), "tools.receptor_prepare")
                receptor = str(root / "target/receptor.pdbqt")
                spec = make_spec("prepare_receptor", config.tools, "receptor_prepare",
                                 ["--read_pdb", str(original), "--write_pdbqt", receptor],
                                 root / "logs/receptor_prepare.log")
                Executor(dry_run=True).run(spec)
            else:
                receptor = str(original)
        assets = {"receptor_pdbqt": receptor, "receptor_pdb": target.get("receptor_pdb")}
        for stage in stages:
            for tool in stage.dependencies:
                require(config.tools["tools"].get(tool, {}), ("repository", "entrypoint"), f"tools.{tool}")
            print(f"[{stage.name}] input={stage.source or 'target assets'}")
            if stage.name == "commercial_followup" and stage.internal_source:
                print("[review] stop after screening; approve candidates and repeat with --resume")
            for spec in commands(config, stage, assets, effective, dry_settings(config, stage)):
                Executor(dry_run=True).run(spec)
        return
    if preflight:
        runnable = [stage for stage in stages if not (stage.name == "commercial_followup" and stage.internal_source)]
        for stage in runnable:
            prepare_settings(config, stage, import_checks=True)
        with tempfile.TemporaryDirectory(prefix="drug-discovery-preflight-") as directory:
            prepare_target(config, runnable, Path(directory), preflight=True)
        status = "preflight_ok"
        if len(runnable) != len(stages):
            status += "; commercial dependencies will be checked after approval"
        print(status)
        return

    repository = Path(__file__).resolve().parents[1]
    implementation = [repository / "run_pipeline.py", *sorted((repository / "pipeline").glob("*.py")),
                      *sorted((repository / "adapters").glob("*.py"))]
    identity = {"experiment": config.experiment, "tools": config.tools, "target": config.target,
                "protocol": config.protocol, "orchestrator": git_identity(repository),
                "implementation": artifact_hashes(implementation)}
    with run_lock(root):
        if not resume and not (root / "workflow.json").is_file() and any(
            path.name not in {".workflow.lock", LOCK_DIRECTORY} for path in root.iterdir()
        ):
            raise ConfigError(f"Existing output directory is not a v2 experiment: {root}")
        manifest_path = root / "workflow.json"
        if resume and manifest_path.is_file():
            identity = resume_identity(manifest_path, identity, Path(__file__).resolve())
            identity = upgrade_retry_identity(manifest_path, identity, repository)
            if retry_failed:
                validate_retry_identity(manifest_path, identity)
        manifest = RunManifest(manifest_path, identity, resume)
        if retry_failed:
            check_retry_order(stages, manifest.data["stages"])
        if not resume:
            atomic_json(effective / "workflow_identity.json", identity)
        assets = None
        launch_settings = {}
        if not resume:
            for stage in stages:
                if stage.name == "commercial_followup" and stage.internal_source:
                    continue
                try:
                    launch_settings[stage.name] = prepare_settings(config, stage)
                except (ConfigError, RuntimeError, OSError) as exc:
                    manifest.data.update(status="blocked", blocked_stage=stage.name, error=str(exc))
                    manifest.save()
                    raise
            if any(stage.name in COMPOUND | {"dock", "boltz2"} for stage in stages):
                assets = prepare_target(config, stages, root, preflight=False)
        final_status = "completed"
        for stage in stages:
            record = manifest.data["stages"].get(stage.name, {})
            if stage.name == "commercial_followup" and stage.internal_source and record.get("status") != "completed":
                review = root / "final/candidates_for_chemist.csv"
                if row_count(review) == 0:
                    for output in stage.outputs:
                        if output.name.endswith("lineage.csv"):
                            write_empty_lineage(output)
                        else:
                            write_empty_candidates(output)
                    manifest.mark("commercial_followup", "skipped", "No candidates for human review")
                    final_status = "completed_empty"
                    continue
                approval = Path(config.experiment["inputs"]["approval_csv"])
                screening_record = manifest.data["stages"].get("screening", {})
                if not resume or not approval.is_file():
                    manifest.mark("review", "awaiting_chemist_review", str(approval))
                    manifest.data["status"] = "awaiting_chemist_review"
                    manifest.save()
                    print(f"Review {root / 'final/candidates_for_chemist.csv'}; save decisions to {approval} and use --resume")
                    return
                if screening_record.get("status") != "completed":
                    raise ConfigError("Commercial approval requires a completed initial screening")
            if record.get("status") == "completed":
                if "boltz2" in stage.dependencies and config.tools["tools"]["boltz2"].get("environment_variables", {}).get("BOLTZ_EXPECTED_VERSION"):
                    if record.get("tools", {}).get("boltz2", {}).get("runtime") != probe(config, "boltz2").get("runtime"):
                        raise ConfigError("Boltz runtime changed for completed stage; use a new run_id")
                if not verify_outputs(record.get("output_hashes", {})):
                    raise ConfigError(f"Recorded output changed for {stage.name}; use a new run_id")
                fingerprints = record.get("input_fingerprints", {})
                paths = [Path(path) for path in fingerprints]
                metadata = {Path(path) for path, digest in fingerprints.items() if isinstance(digest, dict)}
                if any(not path.is_file() for path in paths) or artifact_hashes(paths, metadata=metadata) != fingerprints:
                    raise ConfigError(f"Recorded input changed for {stage.name}; use a new run_id")
                print(f"[{stage.name}] safely reused from workflow manifest")
                continue
            try:
                settings, tools, files = (
                    launch_settings[stage.name] if stage.name in launch_settings else prepare_settings(config, stage)
                )
            except (ConfigError, RuntimeError, OSError) as exc:
                manifest.data.update(status="blocked", blocked_stage=stage.name, error=str(exc))
                manifest.save()
                raise
            if stage.name in COMPOUND | {"dock", "boltz2"} and assets is None:
                assets = prepare_target(config, stages, root, preflight=False)
            if stage.internal_source and stage.source.is_file():
                files.append(stage.source)
                if stage.name == "svr":
                    with stage.source.open(newline="", encoding="utf-8-sig") as handle:
                        files.extend(file_at(stage.source.parent / row[key], f"{key} for {row['molecule_id']}")
                                     for row in csv.DictReader(handle) if row["docking_status"] == "completed"
                                     for key in ("vina_ligand_pdbqt", "vina_pose_pdbqt"))
            if assets and stage.name in COMPOUND | {"dock", "boltz2"}:
                receipt = json.loads((root / "target/prepared.json").read_text())
                files.extend(Path(path) for path in receipt["files"])
                files.extend(Path(path) for path in receipt["identity"]["inputs"])
            info = settings.get("generation", {}).get("generation", {})
            metadata = {path for path in files if path.suffix in {".pt", ".pth", ".ckpt"}
                        } if info and not info.get("strict_checkpoint_integrity") else set()
            fingerprints = artifact_hashes(files, metadata=metadata)
            signature = stable_hash({"settings": settings, "tools": tools, "inputs": fingerprints})
            if record and record.get("signature") != signature:
                if record.get("input_fingerprints") != fingerprints:
                    raise ConfigError(f"Inputs changed for incomplete stage {stage.name}; use a new run_id")
                if record.get("tools") != tools:
                    raise ConfigError(f"Tool version changed for incomplete stage {stage.name}; use a new run_id")
                raise ConfigError(f"Effective configuration changed for incomplete stage {stage.name}; use a new run_id")
            if record and stage.name not in COMPOUND and not retry_failed:
                raise ConfigError(f"Incomplete stage {stage.name}; use a new run_id to preserve artifacts")
            write_effective(effective, stage, settings)
            stage = normalize_molecule_csv(stage, effective)
            specs = list(commands(config, stage, assets or {}, effective, settings))
            history = record.get("attempt_history", [])
            if record and retry_failed:
                if record.get("status") not in {"failed", "interrupted", "running"}:
                    raise ConfigError(f"Stage {stage.name} is not eligible for retry")
                paths = list(stage.outputs) if stage.name in COMPOUND else [root / (
                    "00_generation" if stage.name == "generate" else stage.name
                ), *(spec.log_path for spec in specs)]
                native = root / stage.name if stage.name in {"dock", "boltz2"} else None
                if stage.name in COMPOUND:
                    native_manifest = (root / stage.name if stage.name == "commercial_followup" else root) / "manifest.json"
                    if native_manifest.is_file():
                        paths = [path for path in paths if path.is_file()]
                history = [*history, archive_attempt(root, stage.name, record, paths, native_run=native)]
            manifest.data["stages"][stage.name] = {
                "status": "running", "signature": signature, "input_fingerprints": fingerprints,
                "attempts": len(history) + 1, "attempt_history": history,
                "orchestrator": git_identity(repository),
                "commands": [{"argv": spec.argv, "cwd": str(spec.cwd), "environment": spec.environment,
                              "log": str(spec.log_path)} for spec in specs], "tools": tools,
            }
            manifest.save()
            try:
                outputs = perform(config, stage, assets or {}, effective, settings, tools, retry_failed=retry_failed)
                if stage.name in {"screening", "rescreen"}:
                    current = compound_config(config, assets, stage, effective, {})
                    manifest.data["stages"][stage.name]["scientific"] = scientific_files(current)
                manifest.finish(stage.name, outputs)
                if stage.name == "commercial_followup" and stage.internal_source:
                    manifest.mark("review", "completed", "Approval consumed by commercial_followup")
            except KeyboardInterrupt:
                manifest.fail(stage.name, "Interrupted by user")
                manifest.data["stages"][stage.name]["status"] = "interrupted"
                manifest.data["status"] = "interrupted"
                manifest.save()
                raise
            except Exception as exc:
                manifest.fail(stage.name, str(exc))
                raise
        manifest.data["status"] = final_status
        for key in ("blocked_stage", "error"):
            manifest.data.pop(key, None)
        manifest.save()
        print(f"Workflow completed: {root}")
