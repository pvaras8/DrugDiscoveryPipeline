"""CSV validation and final provenance reporting."""

from __future__ import annotations

import csv
import os
from pathlib import Path
import tempfile
from typing import Any


class OutputValidationError(RuntimeError):
    """Raised when a tool output violates its published schema."""


def csv_headers(path: Path) -> list[str]:
    if not path.is_file():
        raise OutputValidationError(f"Expected CSV not found: {path}")
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.reader(handle)
        try:
            return next(reader)
        except StopIteration as exc:
            raise OutputValidationError(f"CSV has no header: {path}") from exc


def require_columns(path: Path, alternatives: list[set[str]]) -> list[str]:
    headers = csv_headers(path)
    available = set(headers)
    if not any(required <= available for required in alternatives):
        choices = " or ".join(", ".join(sorted(item)) for item in alternatives)
        raise OutputValidationError(f"{path} requires columns {choices}; found {headers}")
    return headers


def read_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8-sig") as handle:
        return [dict(row) for row in csv.DictReader(handle)]


def row_count(path: Path) -> int:
    return len(read_rows(path))


def _atomic_csv(path: Path, fieldnames: list[str], rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows({key: row.get(key, "") for key in fieldnames} for row in rows)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except Exception:
        if os.path.exists(temporary):
            os.unlink(temporary)
        raise


def copy_csv(source: Path, destination: Path) -> None:
    rows = read_rows(source)
    headers = csv_headers(source)
    _atomic_csv(destination, headers, rows)


def write_empty_candidates(destination: Path) -> None:
    _atomic_csv(
        destination,
        ["molecule_id", "smiles", "status", "final_score", "final_rank"],
        [],
    )


def write_empty_lineage(destination: Path) -> None:
    _atomic_csv(
        destination,
        [
            "candidate_id", "query_molecule_id", "query_smiles", "catalog_id",
            "analogue_smiles", "canonical_smiles", "provider", "product_url",
            "morgan_tanimoto", "rdkit_path_tanimoto", "morgan_rank", "rdkit_path_rank",
        ],
        [],
    )


def validate_selected_candidates(selected: Path, evaluated_pool: Path) -> int:
    require_columns(selected, [{"molecule_id", "final_score", "final_rank"}])
    require_columns(evaluated_pool, [{"molecule_id", "SMILES"}, {"molecule_id", "smiles"}])
    rows = read_rows(selected)
    selected_ids = [row["molecule_id"] for row in rows]
    if len(selected_ids) != len(set(selected_ids)):
        raise OutputValidationError(f"Selected candidates contain duplicate molecule IDs: {selected}")
    pool_ids = {row["molecule_id"] for row in read_rows(evaluated_pool)}
    unknown = set(selected_ids) - pool_ids
    if unknown:
        raise OutputValidationError(f"Selected candidates are absent from evaluated pool: {sorted(unknown)}")
    return len(rows)


def validate_commercial_relationship(comparison: Path, pipeline_input: Path) -> tuple[int, int]:
    require_columns(comparison, [{"candidate_id", "query_molecule_id", "canonical_smiles"}])
    require_columns(pipeline_input, [{"molecule_id", "SMILES"}, {"molecule_id", "smiles"}])
    comparison_rows = read_rows(comparison)
    pipeline_rows = read_rows(pipeline_input)
    pipeline_ids = [row["molecule_id"] for row in pipeline_rows]
    if len(pipeline_ids) != len(set(pipeline_ids)):
        raise OutputValidationError("pipeline_input.csv contains duplicate molecule_id values")
    comparison_ids = {row["candidate_id"] for row in comparison_rows}
    missing = comparison_ids - set(pipeline_ids)
    orphaned = set(pipeline_ids) - comparison_ids
    if missing or orphaned:
        raise OutputValidationError(
            f"Commercial lineage mismatch: missing pipeline IDs={sorted(missing)}, "
            f"candidates without provenance={sorted(orphaned)}"
        )
    return len(comparison_rows), len(pipeline_rows)


def build_lineage(
    original_selected: Path,
    comparison: Path,
    commercial_selected: Path,
    destination: Path,
) -> int:
    original = {row["molecule_id"]: row for row in read_rows(original_selected)}
    commercial_rows = read_rows(commercial_selected)
    commercial: dict[str, dict[str, str]] = {}
    for row in commercial_rows:
        molecule_id = row["molecule_id"]
        if molecule_id in commercial:
            raise OutputValidationError(f"Duplicate commercial evaluation row: {molecule_id}")
        commercial[molecule_id] = row
    provenance = [row for row in read_rows(comparison) if row["candidate_id"] in commercial]
    represented = {row["candidate_id"] for row in provenance}
    missing_provenance = set(commercial) - represented
    if missing_provenance:
        raise OutputValidationError(
            f"Selected commercial candidates lack provenance: {sorted(missing_provenance)}"
        )
    output: list[dict[str, Any]] = []
    for relation in provenance:
        query_id = relation["query_molecule_id"]
        if query_id not in original:
            raise OutputValidationError(f"Provenance references unknown original candidate: {query_id}")
        row: dict[str, Any] = dict(relation)
        for key, value in original[query_id].items():
            row[f"original__{key}"] = value
        for key, value in commercial[relation["candidate_id"]].items():
            row[f"commercial__{key}"] = value
        output.append(row)
    base = [
        "candidate_id", "query_molecule_id", "query_smiles", "catalog_id",
        "analogue_smiles", "canonical_smiles", "provider", "product_url",
        "morgan_tanimoto", "rdkit_path_tanimoto", "morgan_rank", "rdkit_path_rank",
    ]
    keys = set().union(*(row.keys() for row in output)) if output else set(base)
    headers = [key for key in base if key in keys] + sorted(keys - set(base))
    _atomic_csv(destination, headers, output)
    return len(output)
