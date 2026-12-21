"""Command construction for native standalone stages and target preparation."""

from pathlib import Path

from pipeline.execution import CommandSpec, make_spec

BRIDGE = str(Path(__file__).with_name("native_api.py").resolve())


def bridge(tools: dict, stage: str, action: str, args: list[str], log: Path,
           tool: str = "drug_repurposing") -> CommandSpec:
    entry = tools["tools"][tool]
    repository = entry["repository"]
    scoped = {**tools, "tools": {**tools["tools"], tool: {**entry, "entrypoint": BRIDGE, "entrypoint_kind": "script"}}}
    return make_spec(stage, scoped, tool, ["--repository", repository, action, *args], log)


def boltz(tools: dict, source: Path, receptor: Path, template: Path, target: dict, options: dict,
          root: Path) -> CommandSpec:
    resources = tools["resources"]
    tool = tools["tools"]["boltz2"]
    native = Path(tool["entrypoint"]).name == "run_boltz_only.py"
    env = tool.get("environment") or options.get("environment", "boltz2")
    args = [
        "--input-csv", str(source), "--template", str(template), "--receptor-pdbqt", str(receptor),
        "--pocket-center=" + ",".join(map(str, target["pocket"]["center"])),
        "--msa-mode", options.get("msa_mode", "auto"), "--boltz-conda-env", env,
        "--msa-cache-dir", tools["paths"].get("boltz_msa_cache", str(root.parent / ".boltz_msa_cache")),
        "--num-gpus", str(resources.get("boltz_num_gpus", 4)),
        "--min-gpu-memory-mb", str(resources.get("boltz_min_gpu_memory_mb", 0)),
        "--runs-root", str(root), "--run-id", "boltz2",
    ]
    if native and tool.get("executable"):
        args += ["--boltz-python-executable", tool["executable"]]
    if resources.get("boltz_gpu_ids"):
        if native:
            args.append("--logical-gpu-ids")
        args += ["--gpu-ids", ",".join(map(str, resources["boltz_gpu_ids"][:resources.get("boltz_num_gpus", 4)]))]
    if target.get("boltz", {}).get("msa_path"):
        args += ["--msa-path", target["boltz"]["msa_path"]]
    if options.get("msa_server_url"):
        args += ["--msa-server-url", options["msa_server_url"]]
    return make_spec("boltz2", tools, "boltz2", args, root / "logs/boltz2.log")


def admet(tools: dict, source: Path, options: dict, root: Path) -> CommandSpec:
    return make_spec("admet_ai", tools, "admet_ai", [
        "--input", str(source), "--output-dir", str(root / "admet_ai"),
        "--smiles-column", options.get("smiles_column", "SMILES"),
        "--batch-size", str(options.get("batch_size", 64)),
    ], root / "logs/admet_ai.log")
