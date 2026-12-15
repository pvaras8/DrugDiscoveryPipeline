"""Small subprocess bridge to APIs in the configured scientific repository."""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
import sys


def atoms_only(path: Path, *, check_preparation: bool = False) -> list[str]:
    lines = path.read_text().splitlines()
    atoms = [line for line in lines if line.startswith("ATOM  ")]
    if not atoms:
        raise ValueError(f"No protein ATOM records in {path}")
    if sum(line.startswith("MODEL ") for line in lines) > 1:
        raise ValueError(f"Multiple models in {path}; supply a single resolved structure")
    if any(len(line) < 54 or line[16] != " " for line in atoms):
        raise ValueError(f"Unresolved alternate locations or incomplete ATOM records in {path}")
    if check_preparation and any(
        line.startswith(("HETATM", "LINK  ", "SSBOND", "CONECT")) for line in lines
    ):
        raise ValueError(
            f"{path} contains heteroatoms or explicit connectivity; "
            "review cofactors, waters and bonding and provide an approved receptor_pdbqt"
        )
    return atoms


def target(args: argparse.Namespace) -> None:
    from repurposing_pipeline.wrappers.affinity_template_wrapper import (
        _extract_sequence_mapping,
        _parse_atoms,
        _residues_within_radius,
        build_affinity_template_from_pdb,
    )
    from repurposing_pipeline.wrappers.meeko_wrapper import receptor_seems_protonated
    from run_boltz_only import validate_template

    center = tuple(float(value) for value in args.center.split(","))
    prepared = args.prepared
    structure = prepared or args.original
    atoms = atoms_only(structure, check_preparation=not prepared and not args.template)
    parsed = _parse_atoms(atoms)
    sequence, unknown, mapping, ordered = _extract_sequence_mapping(parsed, args.chain)
    if not sequence or unknown:
        raise ValueError(f"Chain {args.chain} missing or has unsupported residues in {structure}: {unknown}")
    contacts = _residues_within_radius(parsed, center, 8.0)
    if (args.template_output or args.screening) and not any(contact[0] == args.chain for contact in contacts):
        raise ValueError(f"No residues of chain {args.chain} within 8 Å of pocket center in {structure}")
    if prepared and args.docking:
        protonated, count, hydrogens, ratio = receptor_seems_protonated(prepared)
        if not protonated:
            raise ValueError(f"Receptor appears weakly protonated ({hydrogens}/{count}, {ratio:.3f}): {prepared}")
    if prepared and args.original:
        original_atoms = atoms_only(args.original)
        original_parsed = _parse_atoms(original_atoms)
        orig_sequence, _, orig_mapping, _ = _extract_sequence_mapping(original_parsed, args.chain)
        if (orig_sequence, orig_mapping) != (sequence, mapping):
            raise ValueError("PDB and PDBQT chain residue mappings differ; provide a matching reviewed pair")
        def alpha_coordinates(records: list[str]) -> dict[str, tuple[float, ...]]:
            return {
                line[22:27]: tuple(float(line[i:i+8]) for i in (30, 38, 46))
                for line in records if (line[21].strip() or "A") == args.chain and line[12:16].strip() == "CA"
            }
        original_ca, prepared_ca = alpha_coordinates(original_atoms), alpha_coordinates(atoms)
        if not original_ca or original_ca.keys() != prepared_ca.keys() or any(
            sum((a - b) ** 2 for a, b in zip(original_ca[key], prepared_ca[key])) > 0.25
            for key in original_ca
        ):
            raise ValueError("PDB and PDBQT backbone coordinates do not match in the docking frame")
    report = {"chain": args.chain, "sequence": sequence, "residues": len(ordered), "source": str(structure)}
    if args.template_output:
        if args.template:
            args.template_output.write_bytes(args.template.read_bytes())
        else:
            if any(contact[0] != args.chain for contact in contacts):
                raise ValueError("Pocket contacts another chain; review the target and provide a validated template")
            build_affinity_template_from_pdb(structure, args.template_output, center, chain_id=args.chain)
        validated = validate_template(args.template_output, structure, center, 8.0)
        if validated["ligand_id"] == validated["protein_id"]:
            raise ValueError("The Boltz ligand and protein must have distinct chain IDs; provide a reviewed template")
        if validated["protein_id"] != args.chain:
            raise ValueError(f"Template chain {validated['protein_id']} differs from target chain {args.chain}")
        report["template"] = validated
    if args.screening:
        native_source = args.original or prepared
        source_atoms = atoms_only(native_source)
        native_contacts = _residues_within_radius(_parse_atoms(source_atoms), center, 8.0)
        if any(contact[0] != args.chain for contact in native_contacts):
            raise ValueError("The screening pocket contacts multiple chains; review the single-chain Boltz protocol")
        if args.chain != "A":
            chain_a = [
                line[:21] + "A" + line[22:] for line in source_atoms
                if (line[21].strip() or "A") == args.chain
            ]
            if not args.screening_pdb:
                raise ValueError("Missing destination for native chain A template source")
            args.screening_pdb.write_text("\n".join(chain_a + ["END", ""]))
            native_source = args.screening_pdb
        elif any(
            line.startswith("HETATM") and (line[21].strip() or "A") == args.chain
            for line in native_source.read_text().splitlines()
        ):
            raise ValueError("HETATM records in native chain A would alter the Boltz mapping; supply a reviewed receptor")
        check_template = args.report.with_name("screening_validation.yaml")
        build_affinity_template_from_pdb(native_source, check_template, center, chain_id="A")
        report["screening_template"] = validate_template(check_template, native_source, center, 8.0)
    args.report.write_text(json.dumps(report, indent=2) + "\n")


def rank(args: argparse.Namespace) -> None:
    from repurposing_pipeline.io import write_selected_candidates
    from repurposing_pipeline.ranking import apply_ranking

    with args.input.open(newline="", encoding="utf-8-sig") as source:
        reader = csv.DictReader(source)
        fields = {"molecule_id", "status"}
        for prefix in [f"{name}_" for name in args.rank_target] or [""]:
            fields.update(prefix + key for key in (
                "boltz_status", "boltz_affinity_pred_value", "boltz_affinity_probability_binary"
            ))
        missing = fields - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f"Ranking input is missing: {', '.join(sorted(missing))}")
        rows = list(reader)
    write_selected_candidates(apply_ranking(rows, args.rank_target or None), args.output)


def svr(args: argparse.Namespace) -> None:
    from repurposing_pipeline.wrappers.svr_affinity_wrapper import run_svr_affinity, validate_affinity_cfg

    config = json.loads(args.config.read_text())["affinity"]
    validate_affinity_cfg(config)
    with args.input.open(newline="", encoding="utf-8-sig") as source:
        rows = list(csv.DictReader(source))
    by_id = {}
    for row in rows:
        key = row["molecule_id"]
        if not key.strip() or key in by_id:
            raise ValueError(f"Invalid or duplicate pose molecule_id: {key!r}")
        by_id[key] = row
        if row["docking_status"] == "completed":
            for column in ("vina_ligand_pdbqt", "vina_pose_pdbqt"):
                resolved = (args.input.parent / row[column]).resolve()
                if not resolved.is_file():
                    raise ValueError(f"Missing {column} for {key}: {resolved}")
                row[column] = str(resolved)
    args.output.mkdir(parents=True, exist_ok=True)
    scores = run_svr_affinity(by_id, config, args.output, args.protein_pdb,
                             num_workers=int(config.get("num_workers", 1)))
    if not scores:
        raise ValueError("SVR produced no finite scores; check pose inputs, Open Babel and predictor logs")
    with (args.output / "svr_scores.csv").open("w", newline="") as destination:
        writer = csv.writer(destination)
        writer.writerow(["molecule_id", "svr_score"])
        writer.writerows(scores.items())


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repository", type=Path, required=True)
    subs = parser.add_subparsers(dest="action", required=True)
    inspect = subs.add_parser("target")
    for option in ("original", "prepared", "template", "template-output", "report", "screening-pdb"):
        inspect.add_argument(f"--{option}", type=Path, required=option == "report")
    inspect.add_argument("--center", required=True)
    inspect.add_argument("--chain", required=True)
    inspect.add_argument("--docking", action="store_true")
    inspect.add_argument("--screening", action="store_true")
    for action in ("rank", "svr"):
        command = subs.add_parser(action)
        command.add_argument("--input", type=Path, required=True)
        command.add_argument("--output", type=Path, required=True)
        if action == "rank":
            command.add_argument("--rank-target", action="append", default=[])
        else:
            command.add_argument("--config", type=Path, required=True)
            command.add_argument("--protein-pdb", default="")
    args = parser.parse_args()
    sys.path[:0] = [str(args.repository / "src"), str(args.repository)]
    try:
        {"target": target, "rank": rank, "svr": svr}[args.action](args)
    except (ValueError, KeyError, OSError, RuntimeError) as exc:
        parser.exit(1, f"{args.action}: {exc}\n")


if __name__ == "__main__":
    main()
