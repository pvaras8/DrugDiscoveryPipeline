"""CSV validation and final provenance reporting."""

from __future__ import annotations

import csv
import json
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


def write_candidates_for_chemist(
    selected: Path, destination: Path, lineage: Path | None = None,
) -> int:
    """Preserve ranked scientific columns and append generation provenance/review fields."""
    rows = read_rows(selected)
    provenance: dict[str, list[dict[str, str]]] = {}
    if lineage and lineage.is_file():
        for relation in read_rows(lineage):
            provenance.setdefault(relation["molecule_id"], []).append(relation)
    for row in rows:
        relations = provenance.get(row.get("molecule_id", ""), [])
        row["checkpoint_provenance"] = json.dumps(relations, sort_keys=True) if relations else ""
        row["approved"] = ""
        row["comments"] = ""
    headers = csv_headers(selected)
    for name in ("checkpoint_provenance", "approved", "comments"):
        if name not in headers:
            headers.append(name)
    _atomic_csv(destination, headers, rows)
    return len(rows)


def resolve_approved_molecules(
    approval_csv: Path, source_candidates: Path, destination: Path,
) -> int:
    """Resolve explicit approvals by stable ID and validate molecular identity."""
    source_rows = read_rows(source_candidates)
    source = {row.get("molecule_id", ""): row for row in source_rows}
    if "" in source or len(source) != len(source_rows):
        raise OutputValidationError("Source candidates require unique populated molecule_id values")
    approved_rows = read_rows(approval_csv)
    if not approved_rows:
        _atomic_csv(destination, csv_headers(source_candidates), [])
        return 0
    headers = csv_headers(approval_csv)
    has_decisions = "approved" in headers
    accepted: list[dict[str, str]] = []
    seen: set[str] = set()
    for requested in approved_rows:
        if has_decisions and str(requested.get("approved", "")).strip().lower() not in {"true", "yes", "1", "approved"}:
            continue
        molecule_id = str(requested.get("molecule_id", "")).strip()
        if not molecule_id or molecule_id in seen:
            raise OutputValidationError("Approval input contains missing or duplicate molecule IDs")
        if molecule_id not in source:
            raise OutputValidationError(f"Approved molecule is absent from source evaluation: {molecule_id}")
        original = source[molecule_id]
        supplied_smiles = str(requested.get("SMILES") or requested.get("smiles") or "").strip()
        original_smiles = str(original.get("SMILES") or original.get("smiles") or "").strip()
        if supplied_smiles and supplied_smiles != original_smiles:
            raise OutputValidationError(f"Approved molecular identity does not match source: {molecule_id}")
        accepted.append(original)
        seen.add(molecule_id)
    _atomic_csv(destination, csv_headers(source_candidates), accepted)
    return len(accepted)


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
