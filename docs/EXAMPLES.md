# Ejemplos de ejecución

> Para experimentos nuevos use [la referencia rápida V2](QUICK_REFERENCE.md). Esta página conserva las interfaces nativas y los recorridos de compatibilidad.

## Preparación

Desde la raíz de DrugDiscoveryPipeline. `D` es la raíz del proyecto y `E` apunta a los ejemplos. Ajuste nombres de entornos en el YAML de infraestructura.

```bash
D="$PWD"
E="$D/configs/examples"
pipeline() {
  local scenario="$1"
  shift
  conda run -n drug_discovery_pipeline python "$D/run_pipeline.py" \
    --tools-config "$D/configs/legacy/examples/tools.yaml" --config "$D/configs/legacy/examples/$scenario.yaml" "$@"
}
```

Para los flujos de screening con SVR, utilice el JSON nativo existente en HPC o una copia equivalente adaptada a la ubicación del predictor externo. En esa copia preserve los valores científicos y haga que `affinity.project_dir`, `affinity.script` y los artefactos SVR correspondan a su instalación. El JSON del repositorio presupone las rutas LUSTRE indicadas en [Interfaces](MODULE_INTERFACES.md). `DYRK1A_VINA_CONFIG` debe contener una ruta absoluta. El centro procede del mapa corregido de 6EIF y la caja de 20 Å por eje es el valor nativo por defecto. Confirme ambas entradas antes de usar otro protocolo.

```bash
export DYRK1A_VINA_CONFIG="$D/../drug-repurposing/config/vina.json"
export COMMERCIAL_INDEX_ROOT="$D/../CommercialAnalogSearch/indices"  # Muestra local. Para producción use su índice validado.
```

Use `--dry-run` para inspeccionar el plan y `--preflight` para comprobar requisitos en su instalación. Omita ambos para ejecutar. Cada ejemplo usa un ID de run fijo. Cambie el ID para repetir con otras entradas. Los resultados esperados describen archivos y contratos. El contenido científico depende de la entrada, los modelos y el catálogo.

## Etapas 2–8 y subflujo 2–4

`02_04_generate_to_review.yaml` y `05_08_commercial_approved.yaml` son los dos YAML del flujo completo. Exporte la ruta del CSV de recompensas real y provisione el checkpoint base indicado en `dyrk1a_inference.yaml`. Añada al CSV una fila por checkpoint verificado, con `epoch,reward,checkpoint_path`. Los valores de recompensa usados en la estrategia ponderada deben ser positivos.

```bash
export DYRK1A_REWARD_METADATA=/ruta/absoluta/checkpoint_rewards.csv
pipeline 02_04_generate_to_review --preflight
pipeline 02_04_generate_to_review
```

El primer run termina en `runs/02_04_generate_to_review/final/candidates_for_chemist.csv`. Para ejecutar sólo 2–4, el flujo acaba aquí. Para continuar, prepare una copia para la revisión.

```bash
export SOURCE_EXPERIMENT="$D/runs/02_04_generate_to_review"
export APPROVAL_CSV="$D/runs/dyrk1a_approvals.csv"
cp "$SOURCE_EXPERIMENT/final/candidates_for_chemist.csv" "$APPROVAL_CSV"
```

Marque manualmente las filas aprobadas con `approved=true`, conserve los IDs y deje en blanco las demás. Como alternativa, se admite un CSV formado sólo por IDs explícitamente aprobados, sin columna `approved`. Si incluye SMILES, debe coincidir con el original. Si cambió caja, protocolo o rutas en el primer YAML, copie los valores científicos al YAML comercial antes de ejecutar.

```bash
pipeline 05_08_commercial_approved --preflight
pipeline 05_08_commercial_approved
```

Revise `final/final_commercial_candidates.csv` y `final/final_commercial_lineage.csv` dentro del nuevo run. Confirme los IDs de catálogo con el proveedor antes de decidir qué comprar. La parte de compra es humana.

## Etapa 2 independiente

```bash
pipeline 02_generation --preflight
pipeline 02_generation
```

El resultado esperado es `runs/02_generation/00_generation/generated_unique.csv` y artefactos de procedencia. Si dispone de un único checkpoint PPO puede ejecutar la inferencia nativa sin configurar el orquestador.

```bash
(cd "$D/../PockLigGPT_official" && conda run -n pockliggpt python inference.py \
  --config "$D/configs/native/pockliggpt/dyrk1a_inference.yaml" --checkpoint /ruta/absoluta/dyrk1a_ppo.pt \
  --num-ligands 10 --output "$D/runs/dyrk1a_single_checkpoint.csv")
```

## Etapas 3 y 4 con CSV existente o DrugBank

El ejemplo usa la muestra pequeña de 6EIF. Produce el screening y su ranking asociado.

```bash
pipeline 03_04_repurposing --preflight
pipeline 03_04_repurposing
```

Para aplicar el mismo protocolo a DrugBank, convierta su CSV antes de configurar `input_csv`. Guarde la copia fuera de los repositorios vecinos. Cambie también `run_id` en la copia del YAML que deje junto a los ejemplos para conservar su base de rutas.

```bash
mkdir -p "$D/runs"
python - "$D/../drug-repurposing/input_csvs/drugbank_smiles_con_id.csv" "$D/runs/drugbank_input.csv" <<'PY'
import csv
import sys

with open(sys.argv[1], newline="", encoding="utf-8-sig") as src:
    with open(sys.argv[2], "w", newline="", encoding="utf-8") as dst:
        reader = csv.DictReader(src)
        writer = csv.DictWriter(dst, ["molecule_id", "drugbank_id", "SMILES"])
        writer.writeheader()
        for row in reader:
            writer.writerow({
                "molecule_id": row["drugbank_id"],
                "drugbank_id": row["drugbank_id"],
                "SMILES": row["smiles"],
            })
PY
```

**Etapa 3 sin selección posterior.** Use los comandos de componentes que aparecen más abajo. El protocolo nativo completo llama al ranking automáticamente cuando tiene resultados Boltz. Con Vina y SVR sin Boltz, consulte `final_results.csv` para los scores y espere un CSV seleccionado de sólo cabecera.

**Etapa 4 independiente, API Python.** La función existente reconstruye el ranking del protocolo sobre un CSV de resultados nativos de una diana. Este ejemplo sólo produce una tabla ordenada de candidatos con rango. La diversidad como criterio independiente es una propuesta futura y no tiene YAML ejecutable.

```bash
PYTHONPATH="$D/../drug-repurposing/src" python - \
  "$D/runs/03_04_repurposing/02_original_evaluation/output/final_results.csv" \
  "$D/runs/dyrk1a_reranked.csv" <<'PY'
import csv
from pathlib import Path
import sys
from repurposing_pipeline.io import write_selected_candidates
from repurposing_pipeline.ranking import apply_ranking

with open(sys.argv[1], newline="", encoding="utf-8-sig") as source:
    ranked = apply_ranking(list(csv.DictReader(source)))
write_selected_candidates(ranked, Path(sys.argv[2]))
PY
```

## Etapa 5 independiente y etapa 6 histórica

```bash
conda run -n commercial_search commercial-search compare \
  --input "$E/dyrk1a_smoke.csv" --providers enamine \
  --index-root "$COMMERCIAL_INDEX_ROOT" --mode topk --top-k 2 --cpus 1 \
  --output "$D/runs/dyrk1a_analogues"
```

Para consultar con un YAML nativo de la API y obtener el campo de disponibilidad histórica de `commercial_matches.csv`, ejecute lo siguiente.

```bash
conda run --no-capture-output -n commercial_search python - "$E" "$COMMERCIAL_INDEX_ROOT" "$D/runs/dyrk1a_catalogue" <<'PY'
from pathlib import Path
import sys
from commercial_analog_search.config import load_search_config
from commercial_analog_search.service import CommercialAnalogSearch

examples = Path(sys.argv[1])
config = load_search_config(examples / "05_search_api.yaml")
service = CommercialAnalogSearch(sys.argv[2], config)
print(service.search_file(examples / "dyrk1a_smoke.csv", ["enamine"], sys.argv[3]))
PY
```

La CLI equivalente para una única huella por defecto es `commercial-search search --input CSV --index-root INDICES --mode topk --output DIR`. Los resultados ofrecen IDs y evidencia de catálogo. **Etapa 6, stock vigente** requiere comprobación humana y su automatización es propuesta futura.

## Etapa 7 independiente, alternativas comerciales 5–8 y etapa 8

```bash
export COMMERCIAL_POOL_CSV="$D/runs/dyrk1a_analogues/pipeline_input.csv"
pipeline 07_commercial_rescreen --preflight
pipeline 07_commercial_rescreen
```

En este modo el CSV de selección reevaluada se llama `final/final_original_candidates.csv` porque la rama `evaluate` trata el pool como su entrada original. Puede cruzarlo con `fingerprint_comparison.csv` por `molecule_id`/ `candidate_id`. Para automatizar el linaje, parta del CSV del químico generado en un run con `evaluate` o `generate` y use `05_08_commercial_approved.yaml` como en el flujo completo.

**Etapa 8 independiente.** Ordene la revisión por `final_rank` del pool ya reevaluado, revise ambas similitudes y los proveedores por candidato en el linaje, y documente la confirmación de stock y su decisión. Automatizar la decisión o el pedido es propuesta futura sin YAML ejecutable.

## Sólo docking o docking seguido de SVR

El CLI nativo acepta el perfil JSON [docking_only.vina.json](../configs/native/vina/docking_only.vina.json). El perfil conserva los parámetros Vina del JSON de referencia y desactiva SVR para aislar docking. La ausencia de `--run-boltz` omite esa predicción. El límite de entrada es opcional.

```bash
conda run -n repurposing_full python "$D/../drug-repurposing/run_docking.py" \
  --input-csv "$E/dyrk1a_smoke.csv" \
  --receptor-ready-pdbqt "$D/../drug-repurposing/pdbs/6eif_receptor_prepared.pdbqt" \
  --pocket-center=7.8,17.01,-47.09 --pocket-size=20,20,20 \
  --vina-config "$D/configs/native/vina/docking_only.vina.json" --no-prompt --limit 2 \
  --runs-root "$D/runs" --run-id dyrk1a_docking_only
```

Obtendrá energías y caminos a poses de Vina. Para **docking seguido de SVR**, sustituya el JSON por `"$DYRK1A_VINA_CONFIG"` y use otro ID. Consulte `svr_diagnostics.csv`, `vina_score` y `svr_score`. `run_vina: false` no importa poses de un run ajeno.

**Sólo SVR sobre poses previas, API Python.** Con el predictor externo aprovisionado, pase directamente al wrapper el `vina_results.csv` de un run que conserve los archivos de ligando y pose PDBQT. Si el predictor necesita PDB de proteína, defina `SVR_PROTEIN_PDB` como ruta absoluta. El ejemplo devuelve el mapa de scores por ID y guarda los artefactos del predictor en un directorio nuevo. Un CLI o YAML autónomo para importar poses y validar su procedencia es propuesta futura.

```bash
PYTHONPATH="$D/../drug-repurposing/src" conda run --no-capture-output -n repurposing_full python - \
  "$D/runs/dyrk1a_docking_only/output/vina_results.csv" "$DYRK1A_VINA_CONFIG" \
  "$D/runs/dyrk1a_svr_only" "${SVR_PROTEIN_PDB:-}" <<'PY'
import csv
import json
from pathlib import Path
import sys
from repurposing_pipeline.wrappers.svr_affinity_wrapper import (
    run_svr_affinity,
    validate_affinity_cfg,
)

poses, config, output = map(Path, sys.argv[1:4])
affinity = json.loads(config.read_text())["affinity"]
if not affinity.get("enabled"):
    raise ValueError("El perfil debe habilitar el predictor SVR")
validate_affinity_cfg(affinity)
with poses.open(newline="", encoding="utf-8-sig") as source:
    rows = {row["molecule_id"]: row for row in csv.DictReader(source)}
output.mkdir(parents=True, exist_ok=False)
scores = run_svr_affinity(rows, affinity, output, protein_pdb=sys.argv[4])
print(json.dumps(scores, indent=2))
PY
```

## Sólo Boltz-2

Valide la plantilla y las entradas con el comando siguiente. Para calcular afinidad retire `--validate-only` y utilice el entorno con pesos, recursos y CUDA preparado. `--num-gpus` limita el número solicitado.

```bash
conda run -n boltz2 python "$D/../drug-repurposing/run_boltz_only.py" \
  --input-csv "$E/dyrk1a_smoke.csv" --template "$D/configs/native/boltz/boltz_only_6eif.yaml" \
  --receptor-pdbqt "$D/../drug-repurposing/pdbs/6eif_receptor_prepared.pdbqt" \
  --pocket-center=7.8,17.01,-47.09 --msa-mode empty \
  --msa-cache-dir "${TMPDIR:-/tmp}/boltz-msa-cache" --num-gpus 1 \
  --runs-root "$D/runs" --run-id dyrk1a_boltz_only --validate-only
```

El resultado científico sería `runs/dyrk1a_boltz_only/output/boltz_only_results.csv` con las siete filas de prueba, incluidos fallos. El modo de validación puede ejecutarse con el entorno MolecularFilters, que aporta los imports necesarios para las comprobaciones sin GPU.

## Sólo filtros moleculares, Tox21 y predicciones ADMET-AI

```bash
conda run -n molecular_filters python "$D/../MolecularFilters/run_filters.py" \
  --config "$D/configs/native/molecular_filters/03_filters_tox21.yaml" --input-csv "$E/dyrk1a_smoke.csv" \
  --output-csv "$D/runs/dyrk1a_filters/accepted.csv"
```

Para predecir ADMET-AI sobre el conjunto aceptado, instale el repo en el entorno que elija y ejecute su CLI. Se usa `admet_ai` como nombre local del entorno en este ejemplo.

```bash
conda run -n admet_ai python "$D/../admet_ai_custom/predict_csv.py" \
  --input "$D/runs/dyrk1a_filters/accepted.csv" --smiles-column SMILES \
  --output-dir "$D/runs/dyrk1a_admet" --batch-size 64
```

La salida agrega predicciones y mantiene las filas de entrada en `predictions.csv`. Para caracterizar toda la muestra, use el CSV original. La concatenación de ambos comandos es manual.

## Resultados de la validación

- Los cinco YAML de experimento pasaron `--dry-run`. Los caminos de los activos externos se suministraron como valores de prueba para las comprobaciones que no dependen de su contenido.
- La plantilla 6EIF pasó `--validate-only`. Se verificaron 339 residuos y 15 contactos a 8 Å y la coincidencia con el receptor preparado.
- MolecularFilters ejecutó los modelos incluidos sobre siete filas y produjo tres aceptadas y cuatro rechazadas. Las advertencias de carga de modelos de Chemprop y XGBoost se registraron sin interrumpir la prueba.
- `compare` con siete consultas, `top_k=2` y el índice local de 10 000 registros por huella exportó 24 relaciones y 24 estructuras distintas. La prueba por API con `05_search_api.yaml` completó las siete consultas y produjo 140 coincidencias y 134 candidatos únicos.
- Las pruebas existentes pasaron en los seis repositorios. En PockLigGPT se ejecutó el subconjunto de selección multickpt y en drug-repurposing el de mapeo, Boltz directo y ranking. En ADMET-AI se probaron las interfaces CSV con modelos simulados.
- El preflight de screening del entorno de ejemplo encontró un bloqueo de Conda para `repurposing_full`. En este checkout también faltan los checkpoints de generación y el predictor SVR de las rutas LUSTRE. No se ejecutaron generación, docking, inferencia Boltz ni descargas de bibliotecas durante la auditoría.
