# Propuesta de ejecución unificada por YAML

**Estado: implementado como esquema v2.** La [referencia rápida](QUICK_REFERENCE.md) describe la ejecución actual. Esta página conserva el diseño aprobado y detalla su contrato.

## Decisión de diseño

Una sola entrada para el investigador:

```bash
conda run -n drug_discovery_pipeline python run_pipeline.py --config configs/experiments/dyrk1a_screening.yaml
```

El archivo de experimento referencia perfiles reutilizables de infraestructura, diana y protocolo. Para otro lote de moléculas se cambia el CSV y el ID del experimento. Para otra diana se cambia su referencia. Los recursos de la máquina y los criterios científicos se editan por separado y se versionan por perfil.

| Capa | Quién suele cambiarla | Contenido |
| --- | --- | --- |
| Infraestructura | Administrador de la instalación | Repositorios, Conda o ejecutables, directorios de trabajo, variables de proceso, cachés, índice provisionado, CPU y GPU. |
| Diana | Investigador que prepara la proteína | Receptor PDBQT/PDB, caja y cadena, plantilla o alineamiento Boltz, secuencia y embedding de bolsillo, artefactos PockLigGPT y modelos de afinidad específicos cuando se usen. |
| Protocolo | Responsable científico | Archivos nativos de inferencia, filtros y Vina/SVR, política Boltz, ranking implementado, definición de etapas compuestas y parámetros de búsqueda. |
| Experimento | Investigador que lanza el run | Etapas ordenadas, rutas a CSV o artefactos previos, cuota de generación, aprobaciones, ID y raíz de resultados. |

Un modelo general SVR permanece en el perfil nativo del protocolo. Si la diana necesita un modelo distinto, su perfil aporta la referencia explícita al artefacto. Los pesos base, PPO, tokenizer, semillas y atributos de su representación se resuelven juntos para PockLigGPT. El entorno de ejecución vive en infraestructura. El espacio de búsqueda de Vina y la política MSA siguen teniendo efecto científico y quedan identificados en el manifiesto.

## Interfaces nativas y adaptadores v2

| Función independiente | Interfaz comprobada en el código actual | Integración v2 |
| --- | --- | --- |
| PockLigGPT | `start_from: generate` con `stop_after: generation`. También existe `inference.py`. | Reutilizar el adaptador multickpt y validar sólo los activos de generación. |
| Filtros fisicoquímicos | `run_filters.py --config …` con flags del perfil apropiados. | Reutilizar el adaptador. Resolver un perfil que desactive Tox21, clasificador y filtro de docking para esta ejecución aislada. |
| Tox21 | Misma CLI, con `toxicity: true`, validación y las demás reglas desactivadas. | Segundo perfil del adaptador de filtros. Conservar CSV aceptados, rechazados y resumen. |
| Docking | `run_docking.py` con JSON de docking, SVR desactivado y sin `--run-boltz`. | Adaptar la llamada nativa aislada. Consumir sus poses y métricas de docking. |
| SVR | API Python `run_svr_affinity` sobre poses, con predictor externo. | Adaptador en el entorno de screening. Cargar `vina_results.csv`, validar rutas/IDs y llamar al wrapper. Preservar el manifiesto y predicciones nativas. |
| Boltz-2 | `run_boltz_only.py` con CSV, plantilla y flags. | Adaptador para el lanzador directo y sus controles de validación. |
| ADMET-AI | `predict_csv.py` por flags. | Adaptador de subprocess. Registrar la carpeta generada y sus salidas sin imponer umbrales. |
| Ranking | API `apply_ranking` y exportador `write_selected_candidates`. | Adaptador que lea el esquema nativo, llame a ambas funciones y registre la salida. |
| Búsqueda comercial | `commercial-search compare` y `search`. El adaptador actual usa `compare`. | Exponer `compare` como etapa. La búsqueda de una sola huella sigue disponible en la CLI nativa. |
| Screening completo | `start_from: evaluate`, con adaptadores de filtros y screening. | Reutilizar el flujo como una etapa compuesta con salidas nativas. |
| Campaña completa | Generación a revisión y segundo run `commercial`. | Encadenar ambos tramos con un punto de revisión persistente. El mismo YAML se retoma con `--resume` tras aportar el CSV de aprobación. |
| Drug repurposing | Modo `evaluate` con CSV de la biblioteca normalizado. | Reutilizar screening con su CSV. Conservar `drugbank_id` u otro ID de procedencia. |
| Reevaluación comercial | `evaluate` sobre `pipeline_input.csv` o `commercial` desde aprobaciones. | Dos etapas diferenciadas. `rescreen` parte de un pool y `commercial_followup` conserva aprobación, búsqueda, reevaluación y linaje. |

El screening compuesto sigue llamando a la ruta nativa. Su cuantil Vina/SVR, la selección de elegibles y el ranking quedan acoplados tal como están hoy. Un paso `boltz2` aislado predice sobre las filas que se le entregan. Un paso `rank` aislado consume el esquema de screening. Ninguna de esas dos operaciones reproduce por sí sola el screening completo. La diversidad estructural, la verificación de stock en tiempo real y los pedidos quedan fuera del diseño.

## Archivos de ejemplo completos

Los tres perfiles reutilizables y los experimentos siguientes ilustran el contrato propuesto. Los archivos se distribuyen en las rutas indicadas. `schema_version: 2` activa el contrato v2. Los YAML anteriores conservan `--tools-config`. Las rutas relativas se resuelven desde el archivo que las declara. Las rutas de entradas y salidas de esta muestra suponen la estructura siguiente:

```text
DrugDiscoveryPipeline/
  configs/
    infrastructure/local.yaml
    targets/dyrk1a.yaml
    protocols/reference.yaml
    experiments/*.yaml
    examples/                         # Perfiles nativos ya existentes
  runs/
    imported/vina_results.csv          # Para SVR aislado, conserva las rutas PDBQT
    imported/final_results.csv         # Para ranking aislado, exportado por screening
    imported/pipeline_input.csv        # Para reevaluación de análogos
  input_csvs/dyrk1a_checkpoint_rewards.csv  # Metadatos de pesos reales
  input_csvs/dyrk1a_approvals.csv           # Sólo en campaña comercial
```

### Infraestructura `configs/infrastructure/local.yaml`

Conserve los nombres de entorno que existan en su máquina. Cada ejecutable opcional sustituye el lanzamiento por Conda, como en la interfaz actual. El ejemplo usa el índice local reducido para pruebas.

```yaml
execution:
  conda_executable: conda
tools:
  pockliggpt_generate:
    repository: ../../../PockLigGPT_official
    environment: pockliggpt
    entrypoint: scripts/generate_multi_checkpoint.py
  molecular_filters:
    repository: ../../../MolecularFilters
    environment: molecular_filters
    entrypoint: run_filters.py
  drug_repurposing:
    repository: ../../../drug-repurposing
    environment: repurposing_full
    entrypoint: run_docking.py
  receptor_prepare:
    repository: ../../../drug-repurposing
    environment: repurposing_full
    entrypoint: mk_prepare_receptor.py
    entrypoint_kind: command
  boltz2:
    repository: ../../../drug-repurposing
    environment: boltz2
    entrypoint: run_boltz_only.py
  admet_ai:
    repository: ../../../admet_ai_custom
    environment: admet_ai
    entrypoint: predict_csv.py
  commercial_search:
    repository: ../../../CommercialAnalogSearch
    environment: commercial_search
    entrypoint: commercial-search
paths:
  commercial_index_root: ../../../CommercialAnalogSearch/indices
  commercial_local_cache: ../../runs/cache/commercial
  boltz_msa_cache: ../../runs/cache/msa
resources:
  commercial_cpus: 1
  pockliggpt_device: auto
  vina_processes: 60
  vina_cpu_per_job: 1
  boltz_num_gpus: 4
  boltz_gpu_ids: [0, 1, 2, 3]
  boltz_min_gpu_memory_mb: 0
```

El dispositivo de PockLigGPT y los recursos de Vina y Boltz se fijan en este perfil y se deben adaptar a la asignación del nodo. El modo compuesto traslada esos campos a los nombres de recursos del JSON nativo. En la primera versión, la ruta y el entorno del predictor SVR se heredan del JSON nativo para conservar la compatibilidad. Quedan registrados en la configuración efectiva. El adaptador sigue ejecutándose en `repurposing_full` y el wrapper conserva la llamada a Conda del predictor.

### Diana `configs/targets/dyrk1a.yaml`

```yaml
id: dyrk1a_6eif
chain: A
receptor_pdbqt: ../../../drug-repurposing/pdbs/6eif_receptor_prepared.pdbqt
receptor_pdb: null
pocket:
  center: [7.80, 17.01, -47.09]
  size: [20, 20, 20]
boltz:
  template: ../native/boltz/boltz_only_6eif.yaml
  msa_path: null
pockliggpt:
  compatible_target: dyrk1a_6eif
  pocket_str_path: ../../../PockLigGPT_official/conditioning/pocket_str_dyrk1a.txt
  pocket_emb_path: ../../../PockLigGPT_official/conditioning/pocket_dyrk1a.npy
  base_checkpoint: ../../../PockLigGPT_official/checkpoints/ckpt_zink_chembl_cross_sequence_add.pt
  reward_metadata: ../../input_csvs/dyrk1a_checkpoint_rewards.csv
  checkpoint_dir: null
```

La secuencia y la cadena para Boltz directo ya están en la plantilla. El screening sigue reconstruyendo su plantilla como hace hoy. La plantilla directa queda reservada al paso aislado. PockLigGPT necesita el CSV verificado de recompensas con `epoch,reward,checkpoint_path` y los archivos reales de pesos. Las rutas opcionales del predictor de afinidad de una diana nueva pueden añadirse después de verificar el contrato del modelo. El archivo de recompensas se aprovisiona una vez en la ruta declarada. Los experimentos sin dependencia de diana omiten este perfil.

### Protocolo `configs/protocols/reference.yaml`

```yaml
generation:
  inference_config: ../native/pockliggpt/dyrk1a_inference.yaml
  seed: 42
  strict_checkpoint_integrity: false
  checkpoint_selection:
    strategy: best_per_window
    num_checkpoints: 5
  allocation:
    strategy: reward_weighted
    reward_exponent: 2.0
molecular_filters:
  native_config: ../native/molecular_filters/03_filters_tox21.yaml
  physchem_switches:
    docking: false
    toxicity: false
    chemist: false
  tox21_switches:
    duplicates: false
    docking: false
    logp: false
    qed: false
    sas: false
    mw: false
    hbd: false
    hba: false
    rotatable_bonds: false
    tpsa: false
    chemist: false
docking:
  native_config: ../native/vina/docking_only.vina.json
screening:
  vina_config: ../../../drug-repurposing/config/vina.json
  run_boltz: true
  svr_scope: general
boltz:
  msa_mode: empty
  max_molecules: null
admet_ai:
  smiles_column: SMILES
  batch_size: 64
ranking:
  method: existing_boltz_protocol
commercial_search:
  providers: [enamine]
  mode: topk
  threshold: 0.5
  top_k: 20
  chunk_size: 100000
```

Los perfiles `physchem_switches` y `tox21_switches` se aplican sólo a pasos aislados. El screening mantiene el perfil completo. El adaptador puede materializar una copia efectiva con rutas absolutas ya verificadas y delegar al mismo loader de filtros. `screening.vina_config` es el JSON nativo con Vina/SVR, incluido el proyecto y los modelos del predictor. El ejemplo apunta al perfil de referencia del repositorio vecino. Para una instalación distinta, provisionar una copia con las rutas del predictor y referenciarla una vez desde este perfil. El seguimiento comercial exige los mismos valores científicos y hashes de activos que el screening de origen. Para una reevaluación desde un pool, el investigador selecciona expresamente el perfil de screening del que quiere conservar las condiciones. El JSON y los artefactos referenciados conservan su formato. `ranking.method` sólo reconoce el método existente. El YAML identifica el método y deja los cortes y fórmulas en su función original.

### Experimentos `configs/experiments/`

Cada documento separado por `---` representa un archivo independiente. Guarde cada uno con el nombre indicado en el comentario inicial. La CLI recibe un único documento cada vez. Las configuraciones de un solo paso permiten relanzar funciones con artefactos producidos en cualquier run compatible.

```yaml
# dyrk1a_generate.yaml
schema_version: 2
run_id: dyrk1a_generate
output_root: ../../runs/unified
infrastructure: ../infrastructure/local.yaml
target: ../targets/dyrk1a.yaml
protocol: ../protocols/reference.yaml
steps: [generate]
generation:
  total_molecules: 100
---
# physchem.yaml
schema_version: 2
run_id: physchem
output_root: ../../runs/unified
infrastructure: ../infrastructure/local.yaml
protocol: ../protocols/reference.yaml
steps: [physchem]
inputs:
  molecules_csv: ../examples/dyrk1a_smoke.csv
---
# tox21.yaml
schema_version: 2
run_id: tox21
output_root: ../../runs/unified
infrastructure: ../infrastructure/local.yaml
protocol: ../protocols/reference.yaml
steps: [tox21]
inputs:
  molecules_csv: ../examples/dyrk1a_smoke.csv
---
# dyrk1a_docking.yaml
schema_version: 2
run_id: dyrk1a_docking
output_root: ../../runs/unified
infrastructure: ../infrastructure/local.yaml
target: ../targets/dyrk1a.yaml
protocol: ../protocols/reference.yaml
steps: [dock]
inputs:
  molecules_csv: ../examples/dyrk1a_smoke.csv
---
# dyrk1a_svr.yaml
schema_version: 2
run_id: dyrk1a_svr
output_root: ../../runs/unified
infrastructure: ../infrastructure/local.yaml
target: ../targets/dyrk1a.yaml
protocol: ../protocols/reference.yaml
steps: [svr]
inputs:
  poses_target: dyrk1a_6eif
  vina_results_csv: ../../runs/imported/vina_results.csv
---
# dyrk1a_boltz2.yaml
schema_version: 2
run_id: dyrk1a_boltz2
output_root: ../../runs/unified
infrastructure: ../infrastructure/local.yaml
target: ../targets/dyrk1a.yaml
protocol: ../protocols/reference.yaml
steps: [boltz2]
inputs:
  molecules_csv: ../examples/dyrk1a_smoke.csv
---
# admet_ai.yaml
schema_version: 2
run_id: admet_ai
output_root: ../../runs/unified
infrastructure: ../infrastructure/local.yaml
protocol: ../protocols/reference.yaml
steps: [admet_ai]
inputs:
  molecules_csv: ../examples/dyrk1a_smoke.csv
---
# dyrk1a_ranking.yaml
schema_version: 2
run_id: dyrk1a_ranking
output_root: ../../runs/unified
infrastructure: ../infrastructure/local.yaml
protocol: ../protocols/reference.yaml
steps: [rank]
inputs:
  evaluation_csv: ../../runs/imported/final_results.csv
---
# enamine_analogues.yaml
schema_version: 2
run_id: enamine_analogues
output_root: ../../runs/unified
infrastructure: ../infrastructure/local.yaml
protocol: ../protocols/reference.yaml
steps: [analog_search]
inputs:
  molecules_csv: ../examples/dyrk1a_smoke.csv
---
# dyrk1a_screening.yaml
schema_version: 2
run_id: dyrk1a_screening
output_root: ../../runs/unified
infrastructure: ../infrastructure/local.yaml
target: ../targets/dyrk1a.yaml
protocol: ../protocols/reference.yaml
steps: [screening]
inputs:
  molecules_csv: ../examples/dyrk1a_smoke.csv
---
# dyrk1a_discovery.yaml
schema_version: 2
run_id: dyrk1a_discovery
output_root: ../../runs/unified
infrastructure: ../infrastructure/local.yaml
target: ../targets/dyrk1a.yaml
protocol: ../protocols/reference.yaml
steps: [generate, screening, commercial_followup]
generation:
  total_molecules: 100
inputs:
  approval_csv: ../../input_csvs/dyrk1a_approvals.csv
---
# dyrk1a_repurposing.yaml
schema_version: 2
run_id: dyrk1a_repurposing
output_root: ../../runs/unified
infrastructure: ../infrastructure/local.yaml
target: ../targets/dyrk1a.yaml
protocol: ../protocols/reference.yaml
steps: [screening]
inputs:
  molecules_csv: ../../input_csvs/drugbank_SMILES.csv
---
# dyrk1a_rescreen.yaml
schema_version: 2
run_id: dyrk1a_rescreen
output_root: ../../runs/unified
infrastructure: ../infrastructure/local.yaml
target: ../targets/dyrk1a.yaml
protocol: ../protocols/reference.yaml
steps: [rescreen]
inputs:
  commercial_pool_csv: ../../runs/imported/pipeline_input.csv
---
# dyrk1a_approved_followup.yaml
schema_version: 2
run_id: dyrk1a_approved_followup
output_root: ../../runs/unified
infrastructure: ../infrastructure/local.yaml
target: ../targets/dyrk1a.yaml
protocol: ../protocols/reference.yaml
steps: [commercial_followup]
inputs:
  source_experiment: ../../runs/unified/dyrk1a_screening
  approval_csv: ../../input_csvs/dyrk1a_approvals.csv
```

## Resolución de entradas y salidas

| Paso | Entrada que se exige | Salidas nativas bajo la carpeta del run |
| --- | --- | --- |
| `generate` | Perfil de diana PockLigGPT, metadatos de recompensas y presupuesto positivo | `00_generation/generated_unique.csv` y procedencia |
| `physchem`, `tox21` | `molecules_csv` con `SMILES` | `physchem/accepted.csv` o `tox21/accepted.csv` y sus descartes/resumen |
| `dock` | `molecules_csv`, diana con receptor y caja | `dock/output/vina_results.csv` y poses |
| `svr` | `vina_results_csv` con IDs, estado y PDBQT de ligando y pose | `svr/svr_manifest.csv`, `svr_predictions.csv` si el predictor se ejecuta y logs |
| `boltz2` | `molecules_csv`, plantilla y datos MSA según corresponda | `boltz2/output/boltz_only_results.csv` |
| `admet_ai` | `molecules_csv` | `admet_ai/<subdirectorio_nativo>/predictions.csv`, predicciones reducidas y diagnósticos |
| `rank` | `evaluation_csv` nativo con estado y métricas Boltz | `rank/selected_candidates.csv` |
| `analog_search` | `molecules_csv` de consultas e índices | `analog_search/fingerprint_comparison.csv` y `pipeline_input.csv` |
| `screening` | CSV existente o moléculas de `generate` y diana | `01_filtering/`, `02_original_evaluation/output/`, `final/candidates_for_chemist.csv` |
| `rescreen` | `commercial_pool_csv` producido por `compare` y diana | Salidas de screening y `final/final_original_candidates.csv`. El CSV conserva los IDs comerciales |
| `commercial_followup` | Salida de revisión del paso `screening` o `source_experiment` externo compatible y `approval_csv` | `final/final_commercial_candidates.csv` y `final/final_commercial_lineage.csv` |

El orquestador mantiene el orden solicitado y conecta únicamente contratos explícitos. En los pasos independientes vale el artefacto externo declarado. Una composición puede tomar los artefactos de un paso anterior de la misma ejecución donde exista un contrato. Las combinaciones ambiguas o con entradas ausentes fallan antes de lanzar procesos. Cada capa es propietaria de sus campos. El experimento elige perfiles y aporta sus entradas y límites de ejecución.

## Cambios mínimos y compatibilidad

1. **Cargar perfiles versionados.** Detectar `schema_version: 2` y resolver las tres referencias de perfil. Conservar el launcher anterior y su `--tools-config` para configuraciones existentes. En v2 `infrastructure` sustituye ese argumento. Resolver primero el perfil que declara cada ruta y luego normalizar las rutas, incluyendo variables de entorno. Validar claves desconocidas. Si un perfil contiene un recurso de una etapa que no se ejecutará, diferir su comprobación de existencia.
2. **Planificar y validar por paso.** Construir un plan con entrada, salida, comando, directorio y entorno por etapa. `--dry-run` muestra ese plan sin requerir pesos ni crear el run. `--preflight` valida únicamente las etapas pedidas y sus prerrequisitos, incluidos CSV, pares de PDBQT para SVR y configuración de Boltz. La etapa de revisión debe reportar un estado de espera cuando falte la decisión humana.
3. **Reutilizar los cuatro adaptadores actuales.** Mantener generación, filtros, `compare` y screening. En docking aislado invocar la CLI con su JSON. Para Boltz directo y ADMET-AI añadir lanzadores de subprocess. Para SVR y ranking añadir puntos de entrada pequeños que lean CSV, llamen a sus funciones actuales y reporten artefactos. No trasladar fórmulas, cálculos, conversiones ni lógica de selección al orquestador.
4. **Persistir el límite humano de la campaña.** Escribir el CSV para revisión, terminar con estado `awaiting_chemist_review` y guardar la ruta esperada de aprobación. Tras revisar y guardar ese CSV, el usuario repite el comando con `--resume` y el mismo YAML. Las aprobaciones son una entrada tardía del tramo comercial y su hash se registra cuando se incorpora ese tramo. La identidad científica y los resultados de la primera fase se conservan. Si cambia un archivo científico, exigir otro `run_id`. Si cambian las aprobaciones tras empezar la búsqueda, exigir un nuevo seguimiento comercial.
5. **Probar equivalencia y reanudación.** En casos pequeños, contrastar comandos, parámetros efectivos, esquemas, IDs, estados, rankings y salidas con las rutas actuales. Capturar hashes de perfiles, artefactos científicos y CSV de entrada. Verificar por separado ausencia de GPU, poses perdidas, conjuntos vacíos, aprobación ausente o editada y reintentos. Mantener el JSON Vina efectivo y los manifiestos nativos. Para herramientas estocásticas, conservar semillas, recursos y versiones en el registro. Las comparaciones científicas deben fijar entorno y semilla y aplicar las tolerancias que ya correspondan al módulo.

La selección de diversidad, el stock automatizado y la compra constituyen proyectos científicos u operativos separados.

## Decisiones de implementación y validación

- El orden de resolución es defaults nativos, perfil de protocolo y `overrides`. El perfil de infraestructura prevalece para CPU y GPU. La diana fija los activos estructurales. Las entradas, el presupuesto de generación y la salida se declaran en el experimento. Un `--runs-root` explícito prevalece sobre `output_root`. Las referencias a archivos nativos se cambian en el perfil, conservando el formato de su herramienta.
- El esquema permite sobreescribir `generation` (selección, reparto, semilla, lote y precisión), los interruptores de fisicoquímica y Tox21, los umbrales, el dispositivo y la inferencia de MolecularFilters, un conjunto acotado de ajustes Vina en `docking.settings`/`screening.settings`, la activación de Boltz y sus opciones de MSA/cuota, ADMET-AI y las opciones de comparación comercial. `ranking.method` sólo admite el protocolo existente. La cuota y el cuantil Boltz aplican al screening compuesto. Boltz directo recibe su CSV completo. Las claves desconocidas se rechazan en los perfiles v2 y el experimento. Los archivos nativos delegados conservan su propio contrato.
- Con PDB y PDBQT, se comprueban cadena, mapeo de residuos y correspondencia del esqueleto en el sistema de coordenadas. El chequeo nativo de protonación se aplica para docking. La preparación desde PDB usa Meeko en un directorio de resultados, sin resolución automática de alternativas, cofactores, enlaces explícitos ni varios modelos. Boltz directo reutiliza la plantilla declarada o genera una con el constructor nativo y valida los contactos. Para screening de una cadena distinta de A, la entrada que usa el constructor nativo se guarda como una copia de esa cadena identificada como A. Los ligandos y el receptor de docking siguen usando sus coordenadas originales. Si el bolsillo abarca varias cadenas o el predictor requiere un PDB incompatible, la ejecución solicita revisión estructural. [CLI de preparación de receptor de Meeko](https://meeko.readthedocs.io/en/develop/rec_cli_options.html).
- El perfil de referencia declara `screening.svr_scope: general` para el modelo global. Las nuevas dianas utilizan los mismos artefactos SVR del JSON nativo. `target.svr` permite sustituir ambos archivos de modelo y metadatos para una diana concreta, y los protocolos históricos con `svr_targets` conservan su lista de autorización. `target.pockliggpt.compatible_target` vincula los pesos y activos registrados con el ID de la diana. La declaración de compatibilidad procede del investigador. El sistema verifica su coherencia y los archivos requeridos.
- En una campaña, la decisión humana es una entrada tardía. El orquestador verifica la procedencia del primer tramo y el linaje se genera en el tramo comercial. Los CSV finales, los manifiestos nativos y el registro `workflow.json` se conservan. Ante una interrupción de un paso aislado que haya dejado resultados parciales, use un nuevo `run_id`. Los pasos compuestos conservan las comprobaciones de reanudación nativas.
- Las pruebas con herramientas reales contrastaron filtros fisicoquímicos, Tox21, ranking y búsqueda Enamine con las interfaces nativas, y validaron el mapeo de la plantilla 6EIF desde un PDB. Las pruebas con dobles verificaron PockLigGPT, preparación Meeko, docking, el predictor SVR, inferencia Boltz-2, ADMET-AI y el seguimiento comercial tras la aprobación. La validación del predictor SVR llamó al wrapper nativo con un conversor y un predictor simulados. Las campañas y los cálculos que requieren esos entornos, modelos o GPU quedaron pendientes de una instalación con tales activos.
