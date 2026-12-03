"""CommercialAnalogSearch compare CLI adapter."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pipeline.execution import CommandSpec, make_spec


def command(
    tools: dict[str, Any], experiment: dict[str, Any], input_csv: Path,
    output_dir: Path, cpus: int, log_path: Path,
) -> CommandSpec:
    config = experiment["commercial_search"]
    arguments = [
        "compare",
        "--input", str(input_csv.resolve()),
        "--providers", ",".join(str(item) for item in config["providers"]),
        "--mode", str(config["mode"]),
        "--threshold", str(config["threshold"]),
        "--top-k", str(config["top_k"]),
        "--cpus", str(cpus),
        "--chunk-size", str(config["chunk_size"]),
        "--index-root", str(Path(tools["paths"]["commercial_index_root"]).resolve()),
        "--output", str(output_dir.resolve()),
    ]
    cache = tools.get("paths", {}).get("commercial_local_cache")
    if cache:
        arguments.extend(["--local-cache", str(Path(cache).resolve())])
    return make_spec("03_commercial_search", tools, "commercial_search", arguments, log_path)


def required_outputs(output_dir: Path) -> list[Path]:
    return [output_dir / "fingerprint_comparison.csv", output_dir / "pipeline_input.csv"]
