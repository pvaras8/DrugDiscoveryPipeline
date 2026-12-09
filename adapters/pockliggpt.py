"""PockLigGPT training and sequential multi-checkpoint generation adapters."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pipeline.execution import CommandSpec, make_spec


def training_command(
    tools: dict[str, Any], experiment: dict[str, Any], output_dir: Path, log: Path,
) -> CommandSpec:
    generation = experiment["generation"]
    args = [
        "--pdbqt-path", str(Path(experiment["receptor_pdbqt"]).resolve()),
        f"--center={','.join(str(value) for value in experiment['pocket']['center'])}",
        "--config", str(Path(generation["rl_config"]).resolve()),
        "--", "--output-dir", str(output_dir.resolve()),
    ]
    for option, key in (("--pocket-str-path", "pocket_str_path"), ("--pocket-emb-path", "pocket_emb_path")):
        args.extend([option, str(Path(generation[key]).resolve())])
    return make_spec("00_training", tools, "pockliggpt_train", args, log)


def generation_command(
    tools: dict[str, Any], experiment: dict[str, Any], output_dir: Path,
    reward_metadata: Path, checkpoint_dir: Path | None, log: Path,
) -> CommandSpec:
    cfg = experiment["generation"]
    selection = cfg["checkpoint_selection"]
    allocation = cfg["allocation"]
    args = [
        "--reward-metadata", str(reward_metadata.resolve()),
        "--selection-strategy", selection["strategy"],
        "--num-checkpoints", str(selection["num_checkpoints"]),
        "--allocation-strategy", allocation["strategy"],
        "--reward-exponent", str(allocation["reward_exponent"]),
        "--total-molecules", str(cfg["total_molecules"]),
        "--config", str(Path(cfg["inference_config"]).resolve()),
        "--output-dir", str(output_dir.resolve()),
        "--pocket-str-path", str(Path(cfg["pocket_str_path"]).resolve()),
        "--pocket-emb-path", str(Path(cfg["pocket_emb_path"]).resolve()),
        "--seed", str(cfg["seed"]),
        "--device", str(cfg.get("device", "auto")),
    ]
    if checkpoint_dir:
        args.extend(["--checkpoint-dir", str(checkpoint_dir.resolve())])
    if selection.get("explicit_epochs"):
        args.extend(["--explicit-epochs", ",".join(str(value) for value in selection["explicit_epochs"])])
    if cfg.get("strict_checkpoint_integrity", False):
        args.append("--strict-checkpoint-integrity")
    for option, key in (("--base-checkpoint", "base_checkpoint"), ("--seed-smiles-csv", "seed_smiles_csv"), ("--seed-smiles-column", "seed_smiles_column"), ("--batch-size", "batch_size"), ("--dtype", "dtype"), ("--max-attempt-multiplier", "max_attempt_multiplier")):
        if cfg.get(key) is not None:
            value = Path(cfg[key]).resolve() if key in {"base_checkpoint", "seed_smiles_csv"} else cfg[key]
            args.extend([option, str(value)])
    return make_spec("00_generation", tools, "pockliggpt_generate", args, log)


def generation_outputs(output_dir: Path) -> list[Path]:
    return [output_dir / name for name in (
        "checkpoint_selection.csv", "generated_raw.csv", "generated_unique.csv",
        "generation_lineage.csv", "generation_summary.json",
    )]
