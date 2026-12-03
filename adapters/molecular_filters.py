"""MolecularFilters CLI adapter."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pipeline.execution import CommandSpec, make_spec


def command(
    tools: dict[str, Any], stage: str, input_csv: Path, output_csv: Path,
    config: Path | None, log_path: Path,
) -> CommandSpec:
    arguments = ["--input-csv", str(input_csv.resolve()), "--output-csv", str(output_csv.resolve())]
    if config is not None:
        arguments.extend(["--config", str(config.resolve())])
    return make_spec(stage, tools, "molecular_filters", arguments, log_path)


def outputs(accepted: Path) -> list[Path]:
    return [
        accepted,
        accepted.with_name(f"{accepted.stem}_rejected{accepted.suffix}"),
        accepted.with_name(f"{accepted.stem}_summary{accepted.suffix}"),
    ]
