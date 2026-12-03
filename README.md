# DrugDiscoveryPipeline V1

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

PockLigGPT generation, ADMET integration, multi-target orchestration, and SGE
submission are intentionally outside V1.

## Installation

The runtime needs only Python and PyYAML. Scientific dependencies must remain
inside their existing environments.

Local:

```bash
cd ~/Documents/DrugDiscoveryPipeline
python3 -m venv .venv
.venv/bin/python -m pip install -e '.[test]'
cp configs/tools_local.example.yaml configs/tools_local.yaml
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

- `configs/tools_hpc.yaml` records repository locations, the confirmed Conda
  environments, cache/index paths, and infrastructure resources.
- `configs/tools_local.example.yaml` demonstrates direct virtual-environment
  executables without assuming local Conda environments.
- `configs/example_experiment.yaml` contains an explicitly unvalidated 8PPR
  example. Verify the input and receptor paths before use.

`drug-repurposing` is always launched from `repurposing_full`. It invokes Boltz
internally through `boltz2`; the orchestrator never launches the main protocol
from `boltz2` and never splits Vina, SVR, or Boltz into separate stages.

## Commands

Dry-run (prints dependencies, paths, environments, commands, and logs):

```bash
python run_pipeline.py \
  --config configs/example_experiment.yaml \
  --tools-config configs/tools_hpc.yaml \
  --runs-root runs \
  --dry-run
```

Preflight (also verifies configured Conda environments using `conda run`):

```bash
python run_pipeline.py \
  --config configs/example_experiment.yaml \
  --tools-config configs/tools_hpc.yaml \
  --runs-root runs \
  --preflight
```

Real execution inside an existing SGE allocation:

```bash
python run_pipeline.py \
  --config configs/example_experiment.yaml \
  --tools-config configs/tools_hpc.yaml \
  --runs-root runs
```

Explicit safe resume:

```bash
python run_pipeline.py \
  --config configs/example_experiment.yaml \
  --tools-config configs/tools_hpc.yaml \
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
    ├── final_commercial_candidates.csv
    └── final_commercial_lineage.csv
```

The evaluation directories are native drug-repurposing run directories. Large
docking and Boltz artifacts are not copied.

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
  --config configs/example_experiment.yaml \
  --tools-config configs/tools_hpc.yaml \
  --runs-root runs \
  --preflight
```

The first real scientific validation should use a new run ID and a small
researcher-approved CSV inside an existing SGE allocation. Confirm
`CUDA_VISIBLE_DEVICES` before execution. The orchestrator preserves that
scheduler variable and drug-repurposing retains its four-GPU requested default,
clipping safely to the allocated visible devices.
