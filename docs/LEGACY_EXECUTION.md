> Procedimiento de compatibilidad. Para experimentos nuevos use [la referencia V2](QUICK_REFERENCE.md). Ejecute los comandos desde la raíz del repositorio.

# DrugDiscoveryPipeline V2

Lightweight deterministic orchestration of the published `MolecularFilters`,
`drug-repurposing`, and `CommercialAnalogSearch` command-line interfaces. Each
scientific repository keeps its own environment, models, configuration, and
Git history. The orchestrator contains no scientific models and performs no
scientific ranking or thresholding itself.

## V1 workflow

1. Filter a researcher-supplied molecular CSV.
2. Execute the complete drug-repurposing protocol from `repurposing_full`.
3. Use its `selected_candidates.csv` for optional commercial comparison.
4. Filter unique commercial structures and reevaluate them with exactly the
   same target, pocket, and drug-repurposing configuration.
5. Export unique final candidates and one-to-many molecular lineage.

V2 adds PockLigGPT PPO training, deterministic multi-checkpoint generation,
and a mandatory medicinal-chemist boundary. The original V1 behavior remains
available when `start_from` is omitted (`legacy` mode).

## Starting modes

- `train`: PPO training, checkpoint selection, generation, filtering,
  scientific evaluation, then stop for human review.
- `generate`: use researcher-supplied checkpoint reward metadata without
  repeating training, then follow the same evaluation path.
- `evaluate`: start from an existing molecular CSV and stop for review.
- `commercial`: resolve only explicit approvals against a source experiment,
  then run commercial search, filtering, and the same scientific evaluation.

Training-only and generation-only runs use `generation.stop_after: training`
or `generation.stop_after: generation`. New V2 modes never launch commercial
search automatically.

## Installation

The runtime needs only Python and PyYAML. Scientific dependencies must remain
inside their existing environments.

Local:

```bash
cd ~/Documents/DrugDiscoveryPipeline
python3 -m venv .venv
.venv/bin/python -m pip install -e '.[test]'
cp configs/legacy/tools_local.example.yaml configs/tools_local.yaml
# Edit configs/tools_local.yaml with verified repository/executable paths.
```

Mirmidon, using Mamba:

```bash
cd /LUSTRE/users/pvaras/DrugDiscoveryPipeline
mamba env create -f environment.yml
conda activate drug_discovery_pipeline
```

No scientific environment is installed or modified by these commands.

## Configuration

Infrastructure and experiment configuration are deliberately separate:

- `configs/legacy/tools_hpc.yaml` records repository locations, the confirmed Conda
  environments, cache/index paths, and infrastructure resources.
- `configs/legacy/tools_local.example.yaml` demonstrates direct virtual-environment
  executables without assuming local Conda environments.
- `configs/legacy/example_experiment.yaml` contains an explicitly unvalidated 8PPR
  example. Verify the input and receptor paths before use.
- `configs/legacy/train_to_chemist.example.yaml`, `generate_to_chemist.example.yaml`,
  `evaluate_csv.example.yaml`, and `commercial_approved.example.yaml` document
  the four V2 entry points.

`drug-repurposing` is always launched from `repurposing_full`. It invokes Boltz
internally through `boltz2`; the orchestrator never launches the main protocol
from `boltz2` and never splits Vina, SVR, or Boltz into separate stages.
`evaluation.boltz_max_molecules` defaults to `null`: omitting it or setting it
to `null` forwards no cap, so every molecule in the selected affinity quantile
is evaluated by Boltz-2. A positive integer remains available as an explicit
researcher-defined limit.

## Commands

Dry-run (prints dependencies, paths, environments, commands, and logs):

```bash
python run_pipeline.py \
  --config configs/legacy/example_experiment.yaml \
  --tools-config configs/legacy/tools_hpc.yaml \
  --runs-root runs \
  --dry-run
```

Preflight (also verifies configured Conda environments using `conda run`):

```bash
python run_pipeline.py \
  --config configs/legacy/example_experiment.yaml \
  --tools-config configs/legacy/tools_hpc.yaml \
  --runs-root runs \
  --preflight
```

Real execution inside an existing SGE allocation:

```bash
python run_pipeline.py \
  --config configs/legacy/example_experiment.yaml \
  --tools-config configs/legacy/tools_hpc.yaml \
  --runs-root runs
```

Explicit safe resume:

```bash
python run_pipeline.py \
  --config configs/legacy/example_experiment.yaml \
  --tools-config configs/legacy/tools_hpc.yaml \
  --runs-root runs \
  --resume
```

Resume requires the same effective configurations, tool Git identities, input
and receptor hashes, and commercial index metadata. Completed outputs must
still match their recorded hashes. Native drug-repurposing retry also remains
subject to its own checkpoint compatibility manifest. Failed/incomplete
non-checkpointed stages are preserved and require a new run ID.

## Inputs

The molecular CSV must have an uppercase `SMILES` header because that is the
published MolecularFilters interface. `molecule_id` is preserved when present;
MolecularFilters creates deterministic IDs when it is absent. Duplicate
nonempty IDs are rejected before execution.

The experiment also requires a prepared receptor PDBQT, three pocket-center
coordinates, and three positive pocket dimensions. A receptor PDB is optional.

## Run layout

```text
runs/EXPERIMENT_ID/
├── 00_training/                 # train mode only
├── 00_generation/               # train/generate modes
│   ├── checkpoint_selection.csv
│   ├── generated_raw.csv
│   ├── generated_unique.csv
│   ├── generation_lineage.csv
│   ├── generation_summary.json
│   └── raw_by_checkpoint/
├── experiment.yaml
├── effective_tools.yaml
├── manifest.json
├── summary.json
├── logs/
├── 01_filtering/
├── 02_original_evaluation/
├── 03_commercial_search/
├── 04_commercial_filtering/
├── 05_commercial_evaluation/
└── final/
    ├── final_original_candidates.csv
    ├── candidates_for_chemist.csv
    ├── final_commercial_candidates.csv
    └── final_commercial_lineage.csv
```

The evaluation directories are native drug-repurposing run directories. Large
docking and Boltz artifacts are not copied.

`candidates_for_chemist.csv` preserves the scientific ranking order and all
published columns, adds serialized one-to-many `checkpoint_provenance`, and
adds empty `approved` and `comments` fields. Its terminal state is
`awaiting_chemist_review`; an empty result uses `completed_empty_candidates`.

Checkpoint selection defaults to `best_per_window`: ordered epochs are split
into nonoverlapping integer windows and the maximum reward in each window is
chosen, with earlier epochs winning ties. `best_only` and `explicit_epochs`
are also supported. Normal mode deduplicates repeated paths and epoch aliases
from metadata; strict integrity mode additionally detects content-identical
aliases by SHA-256.

Reward-weighted generation uses `reward ** reward_exponent` (default 2.0).
Quotas use deterministic largest-remainder rounding; any zero allocation is
rebalanced from the largest allocation when the budget permits, and allocations
sum exactly to the requested budget. Weighted allocation rejects zero, negative, missing, or nonfinite
rewards; `uniform` is the explicit alternative.

Checkpoint provenance uses path, epoch, reward, file size, and nanosecond
modification time by default, so normal execution does not read large model
files solely for hashing. Set `generation.strict_checkpoint_integrity: true`
to compute full SHA-256 checkpoint hashes. Strict mode is intentionally slower
and disabled by default; hashes for small configurations, CSVs, manifests, and
generated outputs remain part of normal resume verification.

Standalone multi-checkpoint generation:

```bash
conda run --no-capture-output -n pockliggpt_vina \
  python /LUSTRE/users/pvaras/PockLigGPT_official/scripts/generate_multi_checkpoint.py \
  --reward-metadata /path/checkpoint_rewards.csv \
  --checkpoint-dir /path/checkpoints \
  --config /path/inference.yaml \
  --pocket-str-path /path/target_pocket.txt \
  --pocket-emb-path /path/target_embedding.npy \
  --output-dir /path/new_generation_output \
  --total-molecules 10000 --selection-strategy best_per_window \
  --num-checkpoints 5 --allocation-strategy reward_weighted \
  --reward-exponent 2.0 --seed 42 --device auto
```

Run any complete V2 mode by selecting its configuration:

```bash
python run_pipeline.py --config configs/legacy/train_to_chemist.example.yaml --tools-config configs/legacy/tools_hpc.yaml --runs-root runs
python run_pipeline.py --config configs/legacy/generate_to_chemist.example.yaml --tools-config configs/legacy/tools_hpc.yaml --runs-root runs
python run_pipeline.py --config configs/legacy/evaluate_csv.example.yaml --tools-config configs/legacy/tools_hpc.yaml --runs-root runs
python run_pipeline.py --config configs/legacy/commercial_approved.example.yaml --tools-config configs/legacy/tools_hpc.yaml --runs-root runs
```

## Final schemas

`final_original_candidates.csv` is the published original
`selected_candidates.csv` schema, including `molecule_id`, structures,
`vina_score`, `svr_score`, `selection_score`, `selection_score_method`, Boltz
metrics, `final_score`, and `final_rank` when produced by the scientific tool.

`final_commercial_candidates.csv` has the same schema with one row per selected
unique commercial structure.

`final_commercial_lineage.csv` contains one row per preserved relationship:

```text
candidate_id,query_molecule_id,query_smiles,catalog_id,analogue_smiles,
canonical_smiles,provider,product_url,morgan_tanimoto,rdkit_path_tanimoto,
morgan_rank,rdkit_path_rank,original__vina_score,original__svr_score,
original__final_score,commercial__vina_score,commercial__svr_score,
commercial__final_score,commercial__final_rank,...
```

One commercial candidate can therefore have multiple lineage rows without
duplicating its scientific evaluation row. Relationships are joined only by
`commercial molecule_id == candidate_id`, never by SMILES or row position.

## Empty pools and failures

Empty pools are successful terminal states. Dependent stages are marked
`skipped`, prior artifacts are retained, and header-only final files are
written. Tool failures stop downstream execution and are recorded in the
atomic manifest and `summary.json`; stage logs and partial scientific outputs
remain in place.

## Tests

```bash
pytest -q
```

Tests use fake executables and temporary repositories; they do not execute
docking, Boltz, commercial catalogue searches, or model downloads.

## HPC V1 validation

After updating all repositories on Mirmidon:

```bash
conda activate drug_discovery_pipeline
cd /LUSTRE/users/pvaras/DrugDiscoveryPipeline
pytest -q
python run_pipeline.py \
  --config configs/legacy/example_experiment.yaml \
  --tools-config configs/legacy/tools_hpc.yaml \
  --runs-root runs \
  --preflight
```

The first real scientific validation should use a new run ID and a small
researcher-approved CSV inside an existing SGE allocation. Confirm
`CUDA_VISIBLE_DEVICES` before execution. The orchestrator preserves that
scheduler variable and drug-repurposing retains its four-GPU requested default,
clipping safely to the allocated visible devices.
