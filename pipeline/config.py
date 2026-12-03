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
    for name in required:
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
    for key in ("input_csv", "receptor_pdbqt", "receptor_pdb", "molecular_filters_config", "vina_config"):
        config[key] = _absolute(config.get(key), base)
    if not config.get("input_csv") or not config.get("receptor_pdbqt"):
        raise ConfigError("input_csv and receptor_pdbqt are required")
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
    config["_source"] = str(path.resolve())
    return config


def public_config(config: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in config.items() if not key.startswith("_")}
