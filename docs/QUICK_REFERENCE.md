# Referencia rápida de DrugDiscoveryPipeline

## Antes del primer experimento

Trabaje desde la raíz de `DrugDiscoveryPipeline` con el entorno `drug_discovery_pipeline` activo. Copie [configs/infrastructure/local.yaml](../configs/infrastructure/local.yaml) a un perfil como `workstation.local.yaml` y configure repositorios, Conda o ejecutables, recursos y cachés. Seleccione esa copia con `--infrastructure`. El sufijo `.local.yaml` mantiene la configuración de máquina fuera de Git. El perfil de referencia usa el JSON nativo de Vina/SVR del repositorio vecino. Si el predictor está instalado en otra ruta, guarde una copia local de ese JSON y apunte `screening.vina_config` a ella en [configs/protocols/reference.yaml](../configs/protocols/reference.yaml).

Los pasos aislados sólo requieren las herramientas de su fila. Para preparar PDBQT desde un PDB, instale el comando de receptor de Meeko en `repurposing_full` o configure `tools.receptor_prepare`. [Documentación de Meeko](https://meeko.readthedocs.io/en/develop/rec_cli_options.html).

## Tres pasos

1. **Introduzca los datos.** Ponga los CSV en `input_csvs/` y el PDB en `receptors/`. Use un CSV con `SMILES` y, si dispone de ellos, IDs únicos en `molecule_id`. Filtros y screening aceptan también el encabezado `smiles`.
2. **Edite el YAML correspondiente.** Use un `run_id` nuevo, apunte el campo de entrada al archivo real y seleccione `target` si la fila requiere una diana. Las rutas relativas parten del YAML que las contiene.
3. **Ejecute el comando único**, sustituyendo el nombre por el de la fila elegida.

```bash
python run_pipeline.py --config configs/experiments/dyrk1a_screening.yaml
```

Añada `--dry-run` para ver el plan o `--preflight` para comprobar dependencias. Los ejemplos escriben bajo `runs/unified/<run_id>/`. El archivo `workflow.json` registra estados, comandos y huellas de entrada/salida.

| Quiero hacer | YAML en `configs/experiments/` | Introducir y editar | Resultado bajo el run |
| --- | --- | --- | --- |
| Generar con PockLigGPT | `dyrk1a_generate.yaml` | Perfil `target` con pesos, condicionamiento y CSV de recompensas. Cambie `generation.total_molecules`. | `00_generation/generated_unique.csv` y linaje de generación |
| Filtrar por propiedades | `physchem.yaml` | `inputs.molecules_csv` | `physchem/accepted.csv`, descartes y resumen |
| Predecir Tox21 | `tox21.yaml` | `inputs.molecules_csv`. El checkpoint está incluido en MolecularFilters. | `tox21/accepted.csv` y descartes con `ToxProb_*` |
| Sólo docking | `dyrk1a_docking.yaml` | `inputs.molecules_csv` y `target` | `dock/output/vina_results.csv` y poses |
| Sólo SVR | `dyrk1a_svr.yaml` | `inputs.vina_results_csv` y sus PDBQT originales. Indique `inputs.poses_target` para un modelo registrado por diana. | `svr/svr_scores.csv`, manifiesto del predictor y logs |
| Sólo Boltz-2 | `dyrk1a_boltz2.yaml` | `inputs.molecules_csv` y `target`. La plantilla se construye si se omite. | `boltz2/output/boltz_only_results.csv` y validación de plantilla |
| Predecir ADMET-AI | `admet_ai.yaml` | `inputs.molecules_csv`. Para otra cabecera use `overrides.admet_ai.smiles_column`. | `admet_ai/<subdirectorio_nativo>/predictions.csv` |
| Rehacer ranking | `dyrk1a_ranking.yaml` | `inputs.evaluation_csv`, un `final_results.csv` del screening | `rank/selected_candidates.csv` |
| Buscar análogos | `enamine_analogues.yaml` | `inputs.molecules_csv` y los dos índices Enamine. Puede ajustar `overrides.commercial_search.top_k`. | `analog_search/fingerprint_comparison.csv` y `pipeline_input.csv` |
| Screening completo | `dyrk1a_screening.yaml` | `inputs.molecules_csv`, `target` y perfil compatible de SVR/Boltz | `01_filtering/`, `02_original_evaluation/output/` y `final/candidates_for_chemist.csv` |
| Campaña completa | `dyrk1a_discovery.yaml` | `target`, `generation.total_molecules` y ruta de `inputs.approval_csv`. Siga la pausa de abajo. | Candidatos para revisión, shortlist y linaje comercial |
| Drug repurposing | `dyrk1a_repurposing.yaml` | `inputs.molecules_csv` con su biblioteca. Conserve `drugbank_id` si existe. | `final/candidates_for_chemist.csv` |
| Reevaluar análogos | `dyrk1a_rescreen.yaml` | `inputs.commercial_pool_csv`, el `pipeline_input.csv` de la búsqueda, y `target` | `final/final_original_candidates.csv` con IDs comerciales |
| Obtener shortlist desde aprobaciones existentes | `dyrk1a_approved_followup.yaml` | `inputs.source_experiment`, `inputs.approval_csv` y el mismo perfil científico del origen | `final/final_commercial_candidates.csv` y `final/final_commercial_lineage.csv` |

### Nueva proteína

Copie [new_target.example.yaml](../configs/targets/new_target.example.yaml) en `configs/targets/`. Añada el PDB y complete `id`, `chain`, `receptor_pdb`, `pocket.center` y `pocket.size` en Å. Apunte `target` del experimento a ese YAML. Si ya tiene un PDBQT de la misma estructura, declare `receptor_pdbqt`. El lanzador también lo busca junto al PDB y lo valida antes de reutilizarlo. Con un PDB apto y sin preparado, docking y screening llaman a Meeko. Boltz directo puede construir su plantilla desde el PDB y comprobar secuencia y contactos.

Si la estructura tiene conformaciones alternativas, múltiples modelos, cofactores, enlaces explícitos o un bolsillo que abarca varias cadenas que requiera revisión, resuelva primero esas entradas y proporcione un receptor aprobado. El registro de PockLigGPT se exige sólo para generación. El SVR global de los protocolos compartidos [reference.yaml](../configs/protocols/reference.yaml) y [spacelight_rescreen.yaml](../configs/protocols/spacelight_rescreen.yaml) utiliza `screening.svr_scope: general`. Una diana nueva emplea automáticamente el modelo y los metadatos del JSON nativo de afinidad. Si falta un modelo activo, el run se bloquea.

Para usar en el futuro un SVR específico, añada al perfil de la diana:

```yaml
svr:
  svr_model: ruta/al/modelo.joblib
  svr_meta: ruta/a/metadata.json
```

Las rutas se resuelven desde el YAML de la diana y ambos archivos son obligatorios cuando SVR está activo. El modelo específico tiene prioridad sobre el global. Para evaluar poses externas con este modelo, indique `inputs.poses_target` con el ID correspondiente. Los protocolos anteriores con `svr_targets` siguen funcionando con el ámbito `target` (predeterminado si no se declara `svr_scope`). Un protocolo `general` debe omitir esa lista o declararla vacía. El preflight comprueba los archivos del modelo y el entorno del predictor, e informa del ámbito y archivos seleccionados.

### Pausa de la campaña

El run escribe `final/candidates_for_chemist.csv` y queda en `awaiting_chemist_review`. Copie ese CSV a `inputs.approval_csv`, marque `approved=true` para las filas aceptadas y ejecute de nuevo:

```bash
python run_pipeline.py --config configs/experiments/dyrk1a_discovery.yaml --resume
```

Se verifican y reutilizan la generación y el screening inicial. La shortlist y el linaje quedan en `final/`. La disponibilidad que representa el catálogo es histórica. Confirme stock y condiciones con el proveedor antes de decidir una compra.

### Cambiar un parámetro sin editar el perfil compartido

Añada un bloque `overrides` al YAML de experimento. Ejemplo para una búsqueda comercial:

```yaml
overrides:
  commercial_search:
    top_k: 5
```

El perfil nativo aporta los valores iniciales, el perfil de protocolo aporta sus opciones y `overrides` prevalece en las claves admitidas. La infraestructura fija los recursos y `inputs`/`generation.total_molecules` pertenecen al experimento. El CLI rechaza claves desconocidas. Si cambia un experimento ya ejecutado, asigne otro `run_id`. Consulte el [contrato detallado](YAML_EXECUTION_PROPOSAL.md) para las claves admitidas, la compatibilidad con los YAML anteriores y las comprobaciones realizadas.

### Bloqueo de ejecuciones en Lustre y NFS

Todas las ejecuciones de un mismo `run_id` deben usar la misma versión del lanzador y la misma ruta de resultados compartida. Antes de actualizar desde la versión que usaba `flock`, termine los trabajos de esa versión en todos los nodos. El lanzador actual usa la creación atómica de `.workflow.lock.d` en la carpeta del run. Lustre puede montar clientes con `flock` local o desactivado. [Opciones de montaje de Lustre](https://wiki.lustre.org/Mounting_a_Lustre_File_System_on_Client_Nodes).

Si un trabajo terminó abruptamente, consulte `.workflow.lock.d/owner.json` para ver el PID, el nodo y la fecha UTC. Verifique en el nodo o en el gestor de colas que el trabajo y sus procesos hijos terminaron. Mueva entonces el directorio de bloqueo a un nombre de diagnóstico **fuera de la carpeta del run** y vuelva a invocar el comando con `--resume`. La antigüedad del bloqueo no basta para decidir que el trabajo terminó. Si el directorio carece de metadatos, confirme con el gestor de colas qué trabajos podían escribir allí antes de retirarlo. Si el fallo ocurrió antes de crear `workflow.json`, vuelva a lanzar el comando inicial.

### Planificación, comprobación y recuperación

| Opción | Uso |
| --- | --- |
| `--dry-run` | Imprime el plan sin lanzar las herramientas científicas. |
| `--preflight` | Verifica recursos e imports ligeros de las etapas solicitadas, en el entorno de cada hijo. |
| `--resume` | Reutiliza salidas verificadas con las reglas de reanudación existentes. |
| `--resume --retry-failed` | En V2, archiva un intento incompleto y reintenta tras comprobar su identidad y entradas. |

En LOVELACE, para recuperar una generación cuyo manifiesto usa el perfil privado, mantenga el YAML y el `run_id` efectivos del run. Ejemplo con el experimento distribuido:

```bash
python run_pipeline.py --config configs/experiments/5aan_generate.yaml \
  --infrastructure configs/infrastructure/lovelace.local.yaml --preflight
python run_pipeline.py --config configs/experiments/5aan_generate.yaml \
  --infrastructure configs/infrastructure/lovelace.local.yaml --resume --retry-failed
```

Los logs y artefactos parciales retirados quedan en `attempts/<stage>/`. Lea `workflow.json` para ver el número de intentos y los errores. Los pasos con recuperación nativa conservan los checkpoints compatibles y los artefactos intermedios que éstos necesitan. Una salida completada que no supera la comprobación de integridad, un cambio de entradas o un cambio científico requieren otro `run_id` o restaurar los archivos originales verificados.

### Conservar la configuración de LOVELACE

Los ejemplos versionables usan `configs/infrastructure/local.yaml`. Desde la raíz del repositorio en LOVELACE, seleccione el perfil privado mediante `--infrastructure`. Use la misma opción en el lanzamiento inicial y en `--resume`.

```bash
python run_pipeline.py --config configs/experiments/dyrk1a_screening.yaml \
  --infrastructure configs/infrastructure/lovelace.local.yaml --dry-run
python run_pipeline.py --config configs/experiments/dyrk1a_screening.yaml \
  --infrastructure configs/infrastructure/lovelace.local.yaml --preflight
python run_pipeline.py --config configs/experiments/dyrk1a_screening.yaml \
  --infrastructure configs/infrastructure/lovelace.local.yaml
python run_pipeline.py --config configs/experiments/dyrk1a_screening.yaml \
  --infrastructure configs/infrastructure/lovelace.local.yaml --resume
```

La ruta de la CLI parte del directorio actual. Las rutas internas del perfil parten del propio YAML. El perfil efectivo queda registrado en el manifiesto. Si cambia su ruta resuelta o su configuración efectiva, `--resume` bloquea la reanudación.

La copia local de generación 5AAN está en `configs/private/5aan_generate.local.yaml` y usa `configs/targets/5aan.local.yaml`. El ejemplo público espera un embedding y un CSV de recompensas aprovisionados en `input_csvs/`. Para reanudar un run anterior, use las rutas efectivas y la revisión que registra su manifiesto.

Los enlaces históricos permiten seguir invocando los YAML antiguos. Para reanudar resultados previos, use el checkout y la configuración efectiva registrados por el run. Los manifiestos pueden distinguir cambios de rutas absolutas aunque el contenido científico sea idéntico.

### Boltz 2.2.1 en LOVELACE

El perfil privado `configs/infrastructure/lovelace.local.yaml` selecciona `boltz2_updated` y comprueba la versión y el origen de la instalación antes de ejecutar Boltz. El repositorio de los wrappers sigue siendo `drug-repurposing`. La inferencia y la descarga de MSA usan el Python aislado del entorno seleccionado. El caché compartido de alineamientos A3M se conserva.

Use un `run_id` nuevo al migrar de versión. Las etapas V2 registran la instalación efectiva en `workflow.json` (`stages.<etapa>.tools.boltz2.runtime`), y los lanzadores nativos guardan su identidad en `.checkpoints/experiment_manifest.json`. Los resultados de inferencia se aíslan por identidad del paquete, plantilla y MSA. La versión anterior y los resultados históricos se conservan. Los CSV nuevos incluyen `boltz_version`, las métricas `boltz_*` de confianza y rutas de la estructura, confianza y afinidad del modelo de rango 0.

Compruebe el [contrato de Boltz 2.2.1](https://github.com/jwohlwend/boltz/blob/v2.2.1/docs/prediction.md). Esta versión interpreta `force: true` para `pocket` y `contact`. El guiado de contactos está activado de forma predeterminada en 2.2.1, por lo que se conservan los flags científicos, el radio, el umbral de contacto, la selección de candidatos y el ranking. Las métricas de confianza siguen requiriendo validación geométrica del bolsillo y la precisión frente a datos experimentales está pendiente de evaluación.

#### Preflight y smoke test BACE-1 en Mirmidon

Desde la raíz de DrugDiscoveryPipeline, dentro de una asignación GPU autorizada para el smoke test, prepare un CSV de los cuatro candidatos ya examinados y un experimento V2 aislado. Este ejemplo requiere que estén aprovisionados localmente `configs/targets/bace.yaml`, `configs/protocols/spacelight_rescreen.yaml` e `input_csvs/bace_reevaluacion.csv` con los datos de la campaña. El smoke ejecuta el rescreen integrado con sus filtros y cuantil habituales, y el paso directo de Boltz con las cuatro filas. Use la misma carpeta de entradas y configuración si necesita reanudarlo.

```bash
conda activate drug_discovery_pipeline
export SMOKE_DIR="$PWD/runs/smoke_inputs/bace_boltz221_$(date +%Y%m%d_%H%M%S)"
mkdir -p "$SMOKE_DIR"
python - <<'PY'
import csv
import os
from pathlib import Path
import yaml

root = Path.cwd()
smoke = Path(os.environ["SMOKE_DIR"])
ids = {"BACE_ANALOG_00233", "BACE_ANALOG_00301", "BACE_ANALOG_00363", "BACE_ANALOG_00513"}
with (root / "input_csvs/bace_reevaluacion.csv").open(newline="") as handle:
    rows = [row for row in csv.DictReader(handle) if row["molecule_id"] in ids]
assert len(rows) == 4 and {row["molecule_id"] for row in rows} == ids
source = smoke / "bace_four.csv"
with source.open("w", newline="") as handle:
    writer = csv.DictWriter(handle, fieldnames=["molecule_id", "SMILES"])
    writer.writeheader()
    writer.writerows({"molecule_id": row["molecule_id"], "SMILES": row["smiles"]} for row in rows)
config = {
    "schema_version": 2,
    "run_id": smoke.name,
    "output_root": str(root / "runs/smoke_boltz221"),
    "infrastructure": str(root / "configs/infrastructure/lovelace.local.yaml"),
    "target": str(root / "configs/targets/bace.yaml"),
    "protocol": str(root / "configs/protocols/spacelight_rescreen.yaml"),
    "steps": ["rescreen", "boltz2"],
    "inputs": {"commercial_pool_csv": str(source), "molecules_csv": str(source)},
}
(smoke / "experiment.yaml").write_text(yaml.safe_dump(config, sort_keys=False))
PY

conda run -n boltz2_updated python -I -m boltz.main predict --help
python run_pipeline.py --config "$SMOKE_DIR/experiment.yaml" --dry-run
python run_pipeline.py --config "$SMOKE_DIR/experiment.yaml" --preflight
python run_pipeline.py --config "$SMOKE_DIR/experiment.yaml"
```

Para un intento interrumpido, mantenga la asignación y configuración compatibles y ejecute `python run_pipeline.py --config "$SMOKE_DIR/experiment.yaml" --resume --retry-failed`. Para comprobar reutilización de una ejecución completa, utilice `--resume`. Revise los manifiestos, los logs de cada GPU y `boltz2/output/boltz_only_results.csv`. Las cuatro filas del paso directo deben presentar afinidad finita, confianza y estructuras existentes. La selección del rescreen puede contener menos candidatos por el cuantil y los filtros vigentes. Compruebe los residuos de bolsillo en los CIF, el `force` en los YAML efectivos y la presencia de las restricciones en los registros procesados. Para probar `contact` singular, use una plantilla de prueba explícita con nombres de átomos válidos y un `run_id` independiente.
