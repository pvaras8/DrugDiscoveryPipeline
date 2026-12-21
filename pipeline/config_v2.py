"""Version 2 experiment profiles and explicit protocol overrides."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
import math
import os
from pathlib import Path
import re
from typing import Any

from pipeline.config import ConfigError, load_yaml

STEPS = {
    "generate", "physchem", "tox21", "dock", "svr", "boltz2", "admet_ai",
    "rank", "analog_search", "screening", "rescreen", "commercial_followup",
}
TARGET_STEPS = {"generate", "dock", "boltz2", "screening", "rescreen", "commercial_followup"}
FILTER_SWITCHES = dict.fromkeys((
    "validation", "duplicates", "docking", "logp", "qed", "sas", "mw", "hbd",
    "hba", "rotatable_bonds", "tpsa", "toxicity", "chemist",
), bool)

FILTER_THRESHOLDS = {
    key: {name: (int, float) for name in bounds}
    for key, bounds in {
        "docking": ("maximum", "bad_value"), "logp": ("minimum", "maximum"),
        "qed": ("minimum",), "sas": ("maximum",), "mw": ("maximum",),
        "hbd": ("maximum",), "hba": ("maximum",), "rotatable_bonds": ("maximum",),
        "tpsa": ("maximum",), "toxicity": ("maximum",), "chemist": ("minimum",),
    }.items()
}
VINA_SETTINGS = {
    "exhaustiveness": int, "n_poses": int, "write_n_poses": int,
    "energy_range": (int, float), "fallback_score": (int, float),
    "timeout_seconds": (int, float), "max_mw": (int, float),
    "embed_seed": int, "vina_seed": int,
}

PROTOCOL = {
    "generation": {
        "inference_config": str, "seed": int, "strict_checkpoint_integrity": bool,
        "batch_size": int, "dtype": str, "max_attempt_multiplier": int,
        "checkpoint_selection": {"strategy": str, "num_checkpoints": int, "explicit_epochs": list},
        "allocation": {"strategy": str, "reward_exponent": (float, int)},
    },
    "molecular_filters": {
        "native_config": str, "physchem_switches": FILTER_SWITCHES, "tox21_switches": FILTER_SWITCHES,
        "thresholds": FILTER_THRESHOLDS, "device": str,
        "inference": {"batch_size": int, "num_workers": int, "chunk_size": int},
    },
    "docking": {"native_config": str, "settings": VINA_SETTINGS},
    "screening": {"vina_config": str, "run_boltz": bool, "svr_targets": list, "svr_scope": str, "settings": VINA_SETTINGS},
    "boltz": {"msa_mode": str, "max_molecules": (int, type(None)), "vina_quantile": (int, float), "msa_server_url": str},
    "admet_ai": {"smiles_column": str, "batch_size": int},
    "ranking": {"method": str},
    "commercial_search": {"providers": list, "mode": str, "threshold": (int, float), "top_k": int, "chunk_size": int},
}
OVERRIDES = deepcopy(PROTOCOL)
for section, key in (
    ("generation", "inference_config"), ("molecular_filters", "native_config"),
    ("docking", "native_config"), ("screening", "vina_config"), ("screening", "svr_targets"), ("screening", "svr_scope"),
):
    OVERRIDES[section].pop(key)

PROFILE = {
    "id": str,
    "chain": str,
    "receptor_pdb": (str, type(None)),
    "receptor_pdbqt": (str, type(None)),
    "pocket": {"center": list, "size": list},
    "boltz": {"template": (str, type(None)), "msa_path": (str, type(None))},
    "pockliggpt": {
        "pocket_str_path": str, "pocket_emb_path": str, "base_checkpoint": str,
        "reward_metadata": str, "checkpoint_dir": (str, type(None)),
        "seed_smiles_csv": str, "seed_smiles_column": str, "compatible_target": str,
    },
    "svr": {"svr_model": str, "svr_meta": str},
}
TOOL = {
    "repository": str, "environment": str, "entrypoint": str, "executable": str,
    "environment_variables": dict, "entrypoint_kind": str,
}
TOOLS = ("pockliggpt_generate", "molecular_filters", "drug_repurposing", "boltz2", "admet_ai",
         "commercial_search", "receptor_prepare")
INFRASTRUCTURE = {
    "execution": {"mechanism": str, "conda_executable": str},
    "tools": dict.fromkeys(TOOLS, TOOL),
    "paths": dict.fromkeys(("commercial_index_root", "commercial_local_cache", "boltz_msa_cache"), str),
    "resources": {
        "commercial_cpus": int, "vina_processes": int, "vina_cpu_per_job": int,
        "boltz_num_gpus": int, "boltz_gpu_ids": list, "boltz_min_gpu_memory_mb": int,
        "pockliggpt_device": str,
    },
}
EXPERIMENT = {
    "schema_version": int, "run_id": str, "output_root": str, "infrastructure": str,
    "protocol": str, "target": str, "steps": list, "overrides": OVERRIDES,
    "generation": {"total_molecules": int},
    "inputs": {
        **dict.fromkeys(("molecules_csv", "vina_results_csv", "evaluation_csv", "commercial_pool_csv",
                         "source_experiment", "approval_csv"), str),
        "poses_target": str, "rank_targets": list,
    },
}


def validate_keys(data: Any, schema: dict, label: str) -> None:
    if not isinstance(data, dict):
        raise ConfigError(f"{label} must be a mapping")
    for key, value in data.items():
        name = f"{label}.{key}"
        if key not in schema:
            raise ConfigError(f"Unknown configuration key: {name}")
        expected = schema[key]
        if isinstance(expected, dict):
            validate_keys(value, expected, name)
        elif type(value) not in (expected if isinstance(expected, tuple) else (expected,)):
            raise ConfigError(f"Invalid value type: {name}")


def path_value(value: str, parent: Path) -> str:
    expanded = os.path.expandvars(value)
    if not expanded.strip() or re.search(r"\$(?:\{|[A-Za-z_])", expanded):
        raise ConfigError(f"Unresolved or empty path: {value}")
    return str((parent / Path(expanded).expanduser()).resolve())


def paths(mapping: dict, keys, parent: Path) -> None:
    for key in keys:
        if mapping.get(key) is not None:
            mapping[key] = path_value(mapping[key], parent)


def merge(base: dict, override: dict) -> dict:
    result = deepcopy(base)
    for key, value in override.items():
        result[key] = merge(result.get(key, {}), value) if isinstance(value, dict) else value
    return result


def require(mapping: dict, keys, label: str) -> None:
    missing = [key for key in keys if key not in mapping or mapping[key] in ("", None)]
    if missing:
        raise ConfigError(f"{label} requires {', '.join(missing)}")


def integer(value: Any, label: str, minimum: int, maximum: int | None = None) -> None:
    if type(value) is not int or value < minimum or (maximum is not None and value > maximum):
        raise ConfigError(f"Invalid {label}: {value}")


def check_options(config: dict, protocol: dict, infrastructure: dict, target: dict) -> None:
    steps = config["steps"]
    if not steps or any(type(step) is not str or step not in STEPS for step in steps):
        raise ConfigError("steps must be a non-empty list of supported stage names")
    if len(set(steps)) != len(steps):
        raise ConfigError("steps cannot contain duplicates")
    if "screening" in steps and "rescreen" in steps:
        raise ConfigError("screening and rescreen have the same native output paths; use separate runs")
    if "commercial_followup" in steps and steps[-1] != "commercial_followup":
        raise ConfigError("commercial_followup must be last")
    if set(steps) & TARGET_STEPS:
        require(target, ("id", "pocket"), "target")
        if not (target.get("receptor_pdb") or target.get("receptor_pdbqt")):
            raise ConfigError("target requires receptor_pdb or receptor_pdbqt")
    if target:
        chain = target.get("chain", "A")
        if not re.fullmatch(r"[A-Za-z0-9]", chain):
            raise ConfigError("target.chain must be a single alphanumeric PDB chain")
    if "pocket" in target:
        for key in ("center", "size"):
            values = target["pocket"].get(key, [])
            if len(values) != 3 or any(type(v) not in (int, float) or not math.isfinite(v) for v in values):
                raise ConfigError(f"target.pocket.{key} requires three finite numbers")
        if any(not -10000 < x < 10000 for x in target["pocket"]["center"]):
            raise ConfigError("target.pocket.center values must be within (-10000, 10000)")
        if any(not 0 < x <= 150 for x in target["pocket"]["size"]):
            raise ConfigError("target.pocket.size values must be within (0, 150]")
    for label in ("docking", "screening"):
        for key, value in protocol.get(label, {}).get("settings", {}).items():
            if not math.isfinite(value) or (key not in {"fallback_score", "embed_seed", "vina_seed"} and value <= 0):
                raise ConfigError(f"Invalid {label}.settings.{key}: {value}")
    filters = protocol.get("molecular_filters", {})
    if filters.get("device", "auto") not in {"auto", "cpu", "gpu"}:
        raise ConfigError("molecular_filters.device must be auto, cpu, or gpu")
    for key, value in filters.get("inference", {}).items():
        integer(value, f"molecular_filters.inference.{key}", 0 if key == "num_workers" else 1)
    for key, bounds in filters.get("thresholds", {}).items():
        if any(not math.isfinite(value) for value in bounds.values()):
            raise ConfigError(f"Invalid threshold for {key}")
        if key in {"toxicity", "chemist", "qed"} and any(not 0 <= value <= 1 for value in bounds.values()):
            raise ConfigError(f"molecular_filters.thresholds.{key} must be within [0, 1]")
    screening = protocol.get("screening", {})
    if screening.get("svr_scope", "target") not in {"general", "target"}:
        raise ConfigError("screening.svr_scope must be general or target")
    if screening.get("svr_scope") == "general" and screening.get("svr_targets"):
        raise ConfigError("screening.svr_scope: general requires omitting screening.svr_targets or setting it to []")
    boltz = protocol.get("boltz", {})
    if boltz.get("msa_mode", "auto") not in {"auto", "local", "empty"}:
        raise ConfigError("boltz.msa_mode must be auto, local, or empty")
    if boltz.get("max_molecules") is not None:
        integer(boltz["max_molecules"], "boltz.max_molecules", 1)
    if "vina_quantile" in boltz and not 0 < boltz["vina_quantile"] <= 1:
        raise ConfigError("boltz.vina_quantile must be within (0, 1]")
    search = protocol.get("commercial_search", {})
    if search.get("mode", "topk") not in {"topk", "fixed"}:
        raise ConfigError("commercial_search.mode must be topk or fixed")
    if search.get("providers", ["enamine"]) != ["enamine"]:
        raise ConfigError("commercial_search.providers must be [enamine]")
    if not 0 <= search.get("threshold", 0.5) <= 1:
        raise ConfigError("commercial_search.threshold must be within [0, 1]")
    integer(search.get("top_k", 20), "commercial_search.top_k", 1)
    integer(search.get("chunk_size", 100000), "commercial_search.chunk_size", 10000)
    if protocol.get("ranking", {}).get("method", "existing_boltz_protocol") != "existing_boltz_protocol":
        raise ConfigError("ranking.method must be existing_boltz_protocol")
    resources = infrastructure.get("resources", {})
    for key, default, minimum, maximum in (
        ("commercial_cpus", 1, 1, 64), ("vina_cpu_per_job", 1, 1, None),
        ("boltz_num_gpus", 4, 1, 4), ("boltz_min_gpu_memory_mb", 0, 0, None),
    ):
        integer(resources.get(key, default), key, minimum, maximum)
    if resources.get("vina_processes", -1) != -1:
        integer(resources["vina_processes"], "vina_processes", 1)
    if "boltz_gpu_ids" in resources:
        ids = resources["boltz_gpu_ids"]
        count = resources.get("boltz_num_gpus", 4)
        if len(ids) < count or any(type(i) is not int or i < 0 for i in ids) or len(set(ids)) != len(ids):
            raise ConfigError("boltz_gpu_ids must contain distinct nonnegative IDs for all requested GPUs")
    generation = protocol.get("generation", {})
    integer(config.get("generation", {}).get("total_molecules", 10000), "generation.total_molecules", 1)
    integer(protocol.get("admet_ai", {}).get("batch_size", 64), "admet_ai.batch_size", 1)
    for key in ("batch_size", "max_attempt_multiplier"):
        if key in generation:
            integer(generation[key], f"generation.{key}", 1)
    if generation.get("dtype", "float32") not in {"float32", "float16", "bfloat16"}:
        raise ConfigError("Unsupported generation.dtype")
    selection = generation.get("checkpoint_selection", {})
    if selection.get("strategy", "best_per_window") not in {"best_per_window", "best_only", "explicit_epochs"}:
        raise ConfigError("Unsupported checkpoint_selection.strategy")
    integer(selection.get("num_checkpoints", 5), "num_checkpoints", 1)
    epochs = selection.get("explicit_epochs", [])
    if any(type(epoch) is not int or epoch < 1 for epoch in epochs) or (
        selection.get("strategy") == "explicit_epochs" and not epochs
    ):
        raise ConfigError("explicit_epochs requires positive epoch numbers")
    allocation = generation.get("allocation", {})
    if allocation.get("strategy", "reward_weighted") not in {"reward_weighted", "uniform"}:
        raise ConfigError("Unsupported allocation.strategy")
    exponent = allocation.get("reward_exponent", 2)
    if not math.isfinite(exponent) or exponent <= 0:
        raise ConfigError("reward_exponent must be positive and finite")
    for label, values in (
        ("screening.svr_targets", protocol.get("screening", {}).get("svr_targets", [])),
        ("inputs.rank_targets", config.get("inputs", {}).get("rank_targets", [])),
    ):
        if any(type(value) is not str or not value.strip() for value in values) or len(set(values)) != len(values):
            raise ConfigError(f"{label} must contain distinct non-empty identifiers")


@dataclass(frozen=True)
class ExperimentV2:
    experiment: dict
    tools: dict
    target: dict
    protocol: dict

    @property
    def root(self) -> Path:
        return Path(self.experiment["output_root"]) / self.experiment["run_id"]


def load_v2(source: Path, raw: dict | None = None) -> ExperimentV2:
    experiment = deepcopy(raw) if raw is not None else load_yaml(source)
    validate_keys(experiment, EXPERIMENT, "experiment")
    require(experiment, ("run_id", "infrastructure", "protocol", "steps"), "experiment")
    if experiment.get("schema_version") != 2 or not re.fullmatch(r"[A-Za-z0-9_-]+", experiment["run_id"]):
        raise ConfigError("Expected schema_version: 2 and a run_id with only letters, numbers, underscores, or hyphens")
    parent = source.resolve().parent
    experiment.setdefault("output_root", "runs")
    paths(experiment, ("infrastructure", "protocol", "target", "output_root"), parent)
    inputs = experiment.setdefault("inputs", {})
    paths(inputs, set(inputs) - {"poses_target", "rank_targets"}, parent)
    paths_by_profile = [Path(experiment[key]) for key in ("infrastructure", "protocol")]
    infra, protocol = (load_yaml(path) for path in paths_by_profile)
    validate_keys(infra, INFRASTRUCTURE, "infrastructure")
    validate_keys(protocol, PROTOCOL, "protocol")
    paths(infra.setdefault("paths", {}), INFRASTRUCTURE["paths"], paths_by_profile[0].parent)
    for tool in infra.setdefault("tools", {}).values():
        if tool.get("entrypoint_kind", "script") not in {"script", "command"}:
            raise ConfigError("entrypoint_kind must be script or command")
        paths(tool, ("repository", "executable"), paths_by_profile[0].parent)
        tool.setdefault("environment_variables", {})
    infra.setdefault("execution", {})
    infra.setdefault("resources", {})
    for section, key in (
        ("generation", "inference_config"), ("docking", "native_config"),
        ("molecular_filters", "native_config"), ("screening", "vina_config"),
    ):
        paths(protocol.setdefault(section, {}), (key,), paths_by_profile[1].parent)
    protocol = merge(protocol, experiment.get("overrides", {}))
    target = {}
    if "target" in experiment:
        target_file = Path(experiment["target"])
        target = load_yaml(target_file)
        validate_keys(target, PROFILE, "target")
        require(target, ("id",), "target")
        target.setdefault("chain", "A")
        paths(target, ("receptor_pdb", "receptor_pdbqt"), target_file.parent)
        paths(target.setdefault("boltz", {}), ("template", "msa_path"), target_file.parent)
        paths(target.setdefault("pockliggpt", {}), set(PROFILE["pockliggpt"]) - {"seed_smiles_column", "compatible_target"}, target_file.parent)
        paths(target.setdefault("svr", {}), PROFILE["svr"], target_file.parent)
    check_options(experiment, protocol, infra, target)
    return ExperimentV2(experiment, infra, target, protocol)
