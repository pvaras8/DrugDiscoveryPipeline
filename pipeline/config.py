"""Configuration loading, normalization, and validation."""

from __future__ import annotations

from copy import deepcopy
import os
from pathlib import Path
from typing import Any

import yaml


class ConfigError(ValueError):
    """Raised when pipeline configuration is invalid."""


def load_yaml(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise ConfigError(f"Configuration file not found: {path}")
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise ConfigError(f"Configuration must contain a YAML mapping: {path}")
    return data


def _absolute(value: str | Path | None, base: Path) -> str | None:
    if value in (None, ""):
        return None
    path = Path(os.path.expandvars(str(value))).expanduser()
    return str((path if path.is_absolute() else base / path).resolve())


def load_tools_config(path: Path) -> dict[str, Any]:
    config = deepcopy(load_yaml(path))
    base = path.resolve().parent
    execution = config.setdefault("execution", {})
    execution.setdefault("mechanism", "conda_run")
    execution.setdefault("conda_executable", "conda")
    tools = config.get("tools")
    if not isinstance(tools, dict):
        raise ConfigError("Infrastructure configuration requires a tools mapping")
    required = {"molecular_filters", "drug_repurposing", "commercial_search"}
    missing = required - set(tools)
    if missing:
        raise ConfigError(f"Missing tool configuration: {', '.join(sorted(missing))}")
    for name in tools:
        tool = tools[name]
        if not isinstance(tool, dict):
            raise ConfigError(f"tools.{name} must be a mapping")
        tool["repository"] = _absolute(tool.get("repository"), base)
        if not tool["repository"]:
            raise ConfigError(f"tools.{name}.repository is required")
        if tool.get("executable"):
            tool["executable"] = _absolute(tool["executable"], base)
        tool.setdefault("environment_variables", {})
        if not tool.get("environment") and not tool.get("executable"):
            raise ConfigError(f"tools.{name} requires environment or executable")
        if not tool.get("entrypoint"):
            raise ConfigError(f"tools.{name}.entrypoint is required")
    paths = config.setdefault("paths", {})
    for key in ("commercial_index_root", "commercial_local_cache", "boltz_msa_cache"):
        paths[key] = _absolute(paths.get(key), base)
    resources = config.setdefault("resources", {})
    resources.setdefault("commercial_cpus", 1)
    if int(resources["commercial_cpus"]) < 1:
        raise ConfigError("resources.commercial_cpus must be positive")
    config["_source"] = str(path.resolve())
    return config


def load_experiment_config(path: Path) -> dict[str, Any]:
    config = deepcopy(load_yaml(path))
    base = path.resolve().parent
    run_id = str(config.get("run_id", "")).strip()
    if not run_id or any(char not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-" for char in run_id):
        raise ConfigError("run_id must use only letters, numbers, underscores, and hyphens")
    config["run_id"] = run_id
    start_from = str(config.get("start_from", "legacy")).strip().lower()
    if start_from not in {"legacy", "train", "generate", "evaluate", "commercial"}:
        raise ConfigError("start_from must be train, generate, evaluate, commercial, or legacy")
    config["start_from"] = start_from
    for key in ("input_csv", "receptor_pdbqt", "receptor_pdb", "molecular_filters_config", "vina_config"):
        config[key] = _absolute(config.get(key), base)
    if start_from in {"legacy", "evaluate"} and not config.get("input_csv"):
        raise ConfigError("input_csv is required for evaluate and legacy modes")
    if not config.get("receptor_pdbqt"):
        raise ConfigError("receptor_pdbqt is required")
    pocket = config.get("pocket")
    if not isinstance(pocket, dict):
        raise ConfigError("pocket.center and pocket.size are required")
    for key in ("center", "size"):
        values = pocket.get(key)
        if not isinstance(values, list) or len(values) != 3:
            raise ConfigError(f"pocket.{key} must contain three numbers")
        pocket[key] = [float(value) for value in values]
    if any(value <= 0 for value in pocket["size"]):
        raise ConfigError("pocket.size values must be positive")
    evaluation = config.setdefault("evaluation", {})
    evaluation.setdefault("run_boltz", True)
    evaluation.setdefault("boltz_environment", "boltz2")
    evaluation.setdefault("boltz_msa_mode", "auto")
    evaluation.setdefault("boltz_max_molecules", None)
    if evaluation["boltz_max_molecules"] is not None:
        raw_boltz_limit = evaluation["boltz_max_molecules"]
        if isinstance(raw_boltz_limit, bool) or (
            isinstance(raw_boltz_limit, float) and not raw_boltz_limit.is_integer()
        ):
            raise ConfigError("evaluation.boltz_max_molecules must be null or a positive integer")
        try:
            evaluation["boltz_max_molecules"] = int(raw_boltz_limit)
        except (TypeError, ValueError) as exc:
            raise ConfigError(
                "evaluation.boltz_max_molecules must be null or a positive integer"
            ) from exc
        if evaluation["boltz_max_molecules"] <= 0:
            raise ConfigError("evaluation.boltz_max_molecules must be null or a positive integer")
    if evaluation.get("boltz_msa_path"):
        evaluation["boltz_msa_path"] = _absolute(evaluation["boltz_msa_path"], base)
    if evaluation["boltz_msa_mode"] not in {"empty", "auto", "local"}:
        raise ConfigError("evaluation.boltz_msa_mode must be empty, auto, or local")
    commercial = config.setdefault("commercial_search", {})
    commercial.setdefault("enabled", False)
    commercial.setdefault("providers", ["enamine"])
    commercial.setdefault("mode", "topk")
    commercial.setdefault("top_k", 20)
    commercial.setdefault("threshold", 0.5)
    commercial.setdefault("chunk_size", 100000)
    if commercial["mode"] not in {"topk", "fixed"}:
        raise ConfigError("commercial_search.mode must be topk or fixed")
    if not isinstance(commercial["providers"], list) or not commercial["providers"]:
        raise ConfigError("commercial_search.providers must be a non-empty list")
    generation = config.setdefault("generation", {})
    if start_from in {"train", "generate"}:
        for key in ("inference_config", "pocket_str_path", "pocket_emb_path"):
            generation[key] = _absolute(generation.get(key), base)
            if not generation[key]:
                raise ConfigError(f"generation.{key} is required for {start_from} mode")
        for key in ("checkpoint_dir", "reward_metadata", "rl_config", "base_checkpoint", "seed_smiles_csv"):
            generation[key] = _absolute(generation.get(key), base)
        if start_from == "train" and not generation.get("rl_config"):
            raise ConfigError("generation.rl_config is required for train mode")
        if start_from == "generate" and not generation.get("reward_metadata"):
            raise ConfigError("generation.reward_metadata is required for generate mode")
        generation.setdefault("total_molecules", 10000)
        generation.setdefault("seed", 42)
        generation.setdefault("device", "auto")
        generation.setdefault("strict_checkpoint_integrity", False)
        generation.setdefault("stop_after", "chemist_review")
        selection = generation.setdefault("checkpoint_selection", {})
        selection.setdefault("strategy", "best_per_window")
        selection.setdefault("num_checkpoints", 5)
        selection.setdefault("explicit_epochs", [])
        allocation = generation.setdefault("allocation", {})
        allocation.setdefault("strategy", "reward_weighted")
        allocation.setdefault("reward_exponent", 2.0)
        if generation["stop_after"] not in {"training", "generation", "chemist_review"}:
            raise ConfigError("generation.stop_after must be training, generation, or chemist_review")
        if start_from == "generate" and generation["stop_after"] == "training":
            raise ConfigError("generate mode cannot stop after training because it does not train")
        if not isinstance(generation["strict_checkpoint_integrity"], bool):
            raise ConfigError("generation.strict_checkpoint_integrity must be true or false")
    if start_from == "commercial":
        for key in ("approval_csv", "source_experiment"):
            commercial[key] = _absolute(commercial.get(key), base)
        if not commercial.get("approval_csv") or not commercial.get("source_experiment"):
            raise ConfigError("commercial mode requires commercial_search.approval_csv and source_experiment")
        commercial["enabled"] = True
    config["_source"] = str(path.resolve())
    return config


def public_config(config: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in config.items() if not key.startswith("_")}
