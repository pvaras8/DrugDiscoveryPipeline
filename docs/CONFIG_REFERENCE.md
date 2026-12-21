# Referencia de configuración

> Para experimentos nuevos use [la referencia rápida V2](QUICK_REFERENCE.md). Esta página conserva las interfaces nativas y los recorridos de compatibilidad.

Las claves del orquestador están enumeradas abajo por consumidor. Los loaders conservan claves desconocidas en varios casos, así que parsear un YAML no demuestra que sus claves controlen el flujo. Use sólo las claves documentadas. `_source` y `generation_identity_file` son campos internos. Cada modo se ejecuta con un YAML de experimento y otro de infraestructura.

## Experimento DrugDiscoveryPipeline

Las rutas normalizadas se expanden con variables de entorno y tilde y se resuelven desde el archivo YAML. Exporte las variables antes de ejecutar. Una variable ausente puede quedar como ruta literal. Use números YAML para coordenadas y booleanos YAML para interruptores.

| Clave | Requisito y valor por defecto | Efecto |
| --- | --- | --- |
| `run_id` | Obligatoria | Letras, dígitos, guión o guión bajo. Nombra el directorio de run. |
| `start_from` | `legacy` | `legacy`, `evaluate`, `generate`, `train`, `commercial`. |
| `input_csv` | Obligatoria en `legacy` y `evaluate` | CSV con `SMILES` y, opcionalmente, IDs únicos. En generación se sustituye por la salida única generada. |
| `receptor_pdbqt` | Obligatoria en todos los modos | Estructura preparada que se pasa al docking o entrenamiento. Incluso un stop de generación la exige. |
| `receptor_pdb` | Opcional, `null` | PDB alternativo para reconstruir plantilla Boltz y como entrada de receptor en el motor. |
| `pocket.center` | Obligatoria | Tres coordenadas en Å. |
| `pocket.size` | Obligatoria | Tres longitudes positivas en Å. |
| `molecular_filters_config` | Opcional, `null` | YAML nativo. Omitir usa MolecularFilters/config.yaml. |
| `vina_config` | Opcional, `null` | JSON nativo. Omitir usa drug-repurposing/config/vina.json. |
| `evaluation.run_boltz` | `true` | Añade Boltz al screening. Con `false` la selección final del protocolo queda vacía. |
| `evaluation.boltz_environment` | `boltz2` | Entorno Conda para el proceso Boltz. |
| `evaluation.boltz_msa_mode` | `auto` | `empty`, `auto` o `local`. |
| `evaluation.boltz_msa_path` | Requerida en `local` | A3M o directorio de caché local compatible. |
| `evaluation.boltz_max_molecules` | `null` | Entero positivo con tope poscuantil. Con `null` se omite el flag y rige JSON nativo, `null` en la versión auditada. |
| `evaluation.boltz_vina_quantile` | Opcional, delegado a JSON | Fracción en (0, 1], aplicada al score de selección Vina o SVR. |
| `evaluation.allow_non_protonated_receptor` | `false` | Permite continuar pese al chequeo de protonación. |
| `commercial_search.enabled` | `false` | Activa búsqueda automática en `legacy`. Forzada a `true` en `commercial`. `evaluate`, `generate` y `train` se detienen antes de búsqueda comercial. |
| `commercial_search.providers` | `[enamine]` | Lista no vacía, sólo Enamine registrado. |
| `commercial_search.mode` | `topk` | `topk` o `fixed`. |
| `commercial_search.top_k` | `20` | Entero positivo para topk por consulta/huella. |
| `commercial_search.threshold` | `0.5` | Similitud mínima en fixed. |
| `commercial_search.chunk_size` | `100000` | Tamaño del bloque de huellas, la CLI exige al menos 10 000. |
| `commercial_search.cpus` | `resources.commercial_cpus` | 1–64 y como máximo las disponibles. Se usa `NSLOTS` si está definido. |
| `commercial_search.approval_csv` | Obligatoria en `commercial` | CSV con IDs aprobados y opcionalmente decisiones. |
| `commercial_search.source_experiment` | Obligatoria en `commercial` | Directorio con `experiment.yaml` y `final/candidates_for_chemist.csv`. |

### Bloque `generation`

Se consume en `train` y `generate`. Las claves de caminos de esta tabla se normalizan como rutas del experimento. Los campos que se delegan a inferencia se describen en su sección.

| Clave en `generation` | Requisito y valor por defecto | Efecto |
| --- | --- | --- |
| `inference_config`, `pocket_str_path`, `pocket_emb_path` | Obligatorios en ambos modos | YAML nativo, texto/archivo de secuencia de bolsillo y archivo de embedding. |
| `reward_metadata` | Obligatoria en `generate` | CSV de checkpoints. En `train` el pipeline genera sus propios metadatos. |
| `checkpoint_dir` | Opcional | Base de rutas relativas del CSV en `generate`, por defecto directorio del CSV. |
| `rl_config` | Obligatoria en `train` | YAML nativo PPO. |
| `total_molecules` | `10000` | Cuota antes de deduplicación. |
| `seed` | `42` | Semilla inicial. |
| `device` | `auto` | Dispositivo de Torch, p. ej. `cpu`, `cuda`, `cuda:0`. |
| `strict_checkpoint_integrity` | `false` | Activa SHA-256 de checkpoints además de información de archivo. |
| `stop_after` | `chemist_review` | `training` sólo en `train`, `generation` o `chemist_review`. |
| `checkpoint_selection.strategy` | `best_per_window` | `best_per_window`, `best_only`, `explicit_epochs`. |
| `checkpoint_selection.num_checkpoints` | `5` | Entero positivo para selección por ventanas. |
| `checkpoint_selection.explicit_epochs` | `[]` | Lista de épocas existentes cuando se usa selección explícita. |
| `allocation.strategy` | `reward_weighted` | `uniform` o `reward_weighted`. Ponderar exige recompensa finita positiva. |
| `allocation.reward_exponent` | `2.0` | Exponente positivo finito para la ponderación. |
| `base_checkpoint`, `seed_smiles_csv` | Opcionales | Sobrescriben rutas del YAML de inferencia. |
| `seed_smiles_column`, `batch_size`, `dtype`, `max_attempt_multiplier` | Opcionales | Sobrescriben parámetros de inferencia, con lote y multiplicador positivos y dtype entre `float32`, `float16` y `bfloat16`. |

### Infraestructura

| Clave | Requisito y valor por defecto | Efecto |
| --- | --- | --- |
| `execution.mechanism` | `conda_run` | Se carga y conserva. El ejecutor decide por presencia de `executable`. |
| `execution.conda_executable` | `conda` | Ejecutable para `conda run`. |
| `tools` | Obligatoria | Siempre contiene `molecular_filters`, `drug_repurposing` y `commercial_search`. Añada `pockliggpt_generate` para generación y `pockliggpt_train` para PPO. |
| `tools.<nombre>.repository` | Obligatoria | Ruta al repositorio, también directorio de trabajo. |
| `tools.<nombre>.entrypoint` | Obligatoria | Script relativo `.py` o comando de la CLI. |
| `tools.<nombre>.environment` | Obligatoria sin `executable` | Nombre de entorno para `conda run -n`. |
| `tools.<nombre>.executable` | Alternativa opcional | Ruta a Python para scripts o al CLI para un entrypoint que no termina en `.py`. |
| `tools.<nombre>.environment_variables` | `{}` | Variables inyectadas en el subprocess, convertidas a texto. |
| `paths.commercial_index_root` | Necesaria en rama comercial | Base de índices ya preparados. |
| `paths.commercial_local_cache` | `null` | Caché opcional del índice. |
| `paths.boltz_msa_cache` | `null`; exigida en `auto` con Boltz | Caché persistente de MSA. |
| `resources.commercial_cpus` | `1` | Entero positivo que el preflight limita a CPU asignadas y rango 1–64. |

## PockLigGPT, YAML de inferencia y PPO

Las rutas internas del YAML nativo se interpretan desde el directorio de trabajo de PockLigGPT. OmegaConf carga el YAML y los flags prevalecen para campos que el script sobrescribe. Los defaults siguientes son de código salvo indicación.

| Clave | Requisito y valor por defecto | Uso |
| --- | --- | --- |
| `model.base_checkpoint_path` (alias `model.checkpoint_path`) | Requerido | Checkpoint base con arquitectura y pesos. |
| `model.ppo_checkpoint_path` | Requerido en inferencia directa si falta `--checkpoint` | Pesos PPO. Multickpt usa el CSV de recompensas. |
| `tokenizer.meta_path` | Requerido | Pickle de metadatos de tokens. |
| `conditioning.enabled` | `true`, forzado en inferencia directa y multickpt | En PPO se puede desactivar el condicionamiento. |
| `conditioning.pocket_str_path` o `conditioning.pocket_str` | Requerido con condicionamiento | Archivo o contenido de la secuencia del bolsillo. |
| `conditioning.pocket_emb_path` | Requerido con condicionamiento | Embedding asociado. |
| `conditioning.pocket_emb_aa_start` | Offset del embedding, 2 en los YAML de ejemplo | Alineación entre residuos y tokens del modelo. |
| `data.seed_smiles_csv`, `data.seed_smiles_column` | Requeridos | Alias `data.smiles_csv` y `data.smiles_column` aceptados en inferencia directa. |
| `generation.num_ligands` | Positivo, `0` se rechaza | Inferencia directa. En multickpt se fija la cuota por checkpoint. |
| `generation.batch_size` | `64` | Lote de inferencia. |
| `generation.max_attempt_multiplier` | `10` | Intentos máximos en función de la cuota. |
| `generation.seq_length`, `generation.top_k`, `generation.temperature` | Requeridos por el agente | Longitud, filtro de muestreo y temperatura. El YAML de ejemplo usa 156, 10 y 0.9. |
| `prompt.initial_ligand_tokens` | `7` | Longitud de prefijo de ligando. |
| `system.device`, `system.dtype`, `system.seed` | `auto`, dtype requerido salvo flag, `42` con fallback a `seed` superior | Dispositivo, precisión y reproducibilidad para inferencia directa. CPU fuerza float32. Multickpt aporta dispositivo y semilla por CLI. |
| `output.csv_path`, `output.attention_dir` | `generated_ligands.csv`, opcional sin directorio | CSV directo y ruta opcional de atención en el agente. |

PPO usa `config/rl/sequence_add.yaml` como perfil de referencia y requiere `model.checkpoint_path`, `tokenizer.meta_path`, `data.smiles_csv`, `data.smiles_column`, `system.train_device`, `system.ref_device`, `system.dtype` y los bloques de condicionamiento y generación del modelo. `seed` es opcional. En `rl`, el trainer lee `batch_size, lr, prompt_batch_size, num_rollouts, epochs, ppo_epochs, kl_coef, gamma, lam, cliprange, cliprange_value, vf_coef`. El perfil los fija en 64, 3e-5, 256, 256, 30, 4, .005, .99, .95, .2, .1 y 1, respectivamente. Son valores del perfil, y la mayoría se indexan directamente.

`reward.providers` elige proveedores registrados como `docking` y `rdkit_props` y `reward.combiner` selecciona cómo combinarlos, por ejemplo `docking_logp` o `docking_only`. El bloque `reward.docking` referencia `script`, `vars_file`, `output_prefix` y `output_column`. Los ajustes de salida PPO incluyen `output.ppo_ckpt_path`, `loss_history_file`, `save_trajectories` (default de trainer `false`), `trajectories_dir` opcional y `checkpoint_metadata_file` opcional. El wrapper de entrenamiento establece sus propias rutas de run.

Los YAML de `config/training/` (ZINC20 y finetuning ChEMBL/CrossDocked) y de `config/tokenization/` pertenecen a los scripts nativos de preparación y entrenamiento del modelo base. Se ejecutan con `scripts/train.py --config …` y `scripts/tokenize_dataset.py --config …`. El orquestador sólo conecta el entrenamiento PPO y la inferencia. Los valores de preparación y entrenamiento base quedan en sus perfiles nativos; no se usan como YAML de experimento.

## MolecularFilters

Todos los campos son opcionales en una sobreescritura. El loader combina recursivamente el YAML con `MolecularFilters/config.yaml`. `device` admite `auto` (default), `cpu` y `gpu`. Cada `filters.<nombre>` en la tabla vale `true` por defecto. Desactivarlo omite su regla. Los descriptores se calculan antes de aplicar los interruptores.

| Filtro | Claves `thresholds.<filtro>` y defaults | Regla |
| --- | --- | --- |
| `validation` | Sin umbral | Requiere SMILES válido. |
| `duplicates` | Sin umbral | Conserva una estructura canónica por mejor `Docking`, con orden de entrada como desempate. |
| `docking` | `maximum: -6.0`, `bad_value: -6.0` | Descarta el centinela; permite hasta el máximo y permite ausentes. |
| `logp` | `minimum: 1.5`, `maximum: 4.0` | Intervalo inclusivo. |
| `qed` | `minimum: 0.50` | Mínimo inclusivo. |
| `sas` | `maximum: 4.0` | Máximo inclusivo. |
| `mw` | `maximum: 500` | Masa molecular máxima. |
| `hbd`, `hba` | `maximum: 5`, `maximum: 10` | Donadores y aceptores. |
| `rotatable_bonds` | `maximum: 10` | Enlaces rotables. |
| `tpsa` | `maximum: 140` | Superficie polar topológica. |
| `toxicity` | `maximum: 0.50` | Cada probabilidad Tox21 debe ser estrictamente menor. |
| `chemist` | `minimum: 0.50` | Probabilidad del clasificador, mínimo inclusivo. |

`models.toxicity` apunta a `models/epoch=19-step=1960-2.ckpt` y `models.chemist` a `models/chemist_filter_v2.joblib`. Si mueve el YAML o usa un override fuera del repo, especifique rutas absolutas para evitar la lógica de resolución de los modelos relativos. `03_filters_tox21.yaml` reproduce el perfil nativo y enlaza su directorio models para conservar esa resolución. `inference.batch_size: 256`, `num_workers: 0` y `chunk_size: 50000` controlan las cargas de Tox21.

## drug-repurposing, JSON Vina/SVR y YAML Boltz

`run_docking.py` lee **JSON**. La tabla distingue el fallback del código de los valores del `config/vina.json` distribuido. La CLI gobierna si Boltz se ejecuta.

| Clave JSON | Fallback nativo | Perfil distribuido | Efecto |
| --- | --- | --- | --- |
| `run_vina` | true | true | Activa docking. |
| `num_processors`, `vina_cpu_per_job` | -1, 1 | 60, 1 | Procesos y CPU por trabajo. |
| `exhaustiveness`, `n_poses`, `write_n_poses` | 16, 10, 10 | 8, 5, 5 | Búsqueda y número de poses calculadas/escritas. |
| `energy_range`, `fallback_score`, `timeout_seconds`, `max_mw` | 3.0, -1.0, 300, 600 | 3.0, -1.0, 150, 500 | Ventana energética, score de fallback, timeout y corte de masa. |
| `sf_name`, `embed_seed`, `vina_seed`, `save_every` | vina, 42, 12345, 25 | defaults de código | Función de puntuación, semillas y frecuencia de guardado. |
| `boltz_vina_quantile`, `boltz_max_molecules` | .25, null | .25, null | Cuantil previo y límite de elegibles. La CLI puede sobrescribir ambos. |
| `boltz_conda_env`, `boltz_python_executable` | cadenas vacías | omitidos | Entorno o Python explícito; CLI nativa ofrece ambos flags. |
| `boltz_num_gpus`, `boltz_gpu_ids`, `boltz_min_gpu_memory_mb` | 4, rango desde 0, 0 | 4, [0,1,2,3], 0 | 1–4 GPUs, IDs lógicos únicos y memoria mínima. |
| `boltz_msa_mode`, `boltz_msa_path`, `boltz_msa_cache_dir` | empty, vacío, caché bajo runs-root | empty, omitido, vacío | Política y localización de MSA. |
| `boltz_msa_server_url` | https://api.colabfold.com | mismo valor | Servidor en modo auto. |
| `affinity.enabled` | false | true | Activa predictor sobre poses Vina. |

Con `affinity.enabled: true`, configure `affinity.script` y `project_dir` y especifique `model` (`svr_fp_pose` o `dimenet`). El predictor se ejecuta por defecto con `python_bin: python`. Las rutas de `svr_model`, `svr_meta`, `dimenet_model` pueden ser absolutas o relativas a `project_dir`. Sus defaults efectivos en la construcción del comando son `checkpoints/svr_affinity_fp_pose_model.joblib`, `checkpoints/svr_affinity_fp_pose_metadata.json` y `checkpoints/dimenet_model.pt`. Con DimeNet, `protein_pdb` se exige y `device` por defecto es `cpu`. La compatibilidad del predictor externo se debe verificar en esa instalación.

En V2, los protocolos compartidos usan `screening.svr_scope: general` con los pesos y metadatos definidos en `screening.vina_config`. No requieren `screening.svr_targets`. Los YAML previos que declaran `svr_targets` conservan el ámbito `target` por defecto. Un protocolo `general` puede omitir esa lista o establecerla vacía. Un perfil de diana con `svr.svr_model` y `svr.svr_meta` sustituye ambos archivos en cualquiera de los ámbitos. Las rutas del perfil se resuelven relativamente al YAML de la diana. El preflight conserva los controles de disponibilidad de los modelos y entornos. Para poses externas con un SVR específico o una lista de dianas, se exige `inputs.poses_target` coherente con `target.id`.

`affinity.conda_env` vacío usa el Python indicado. `activation: conda_run` admite también `source_activate`. `conda_bin` por defecto es `conda`, `obabel_bin` es `obabel` y `obabel_conda_env` hereda el entorno del predictor si se omite. `num_workers` hereda el número de procesos Vina cuando lo llama el protocolo y `internal_threads` vale 1. `score_column: predicted_affinity_kcal_mol` elige la columna, y `selection: min` admite `min`, `max`, `first` sobre predicciones del mismo ligando. El perfil contiene `fallback_to_vina: false`; este campo no habilita sustitución de scores en el flujo actual.

**Boltz-only.** La [plantilla comentada](../configs/native/boltz/boltz_only_6eif.yaml) utiliza `version: 1`, `sequences` con proteína y ligando en segunda posición, `constraints[].pocket` con `binder` y `contacts` y `properties[].affinity.binder`. Los IDs deben coincidir entre entidades y referencias. `protein.id`, `protein.sequence` y `ligand.id` son necesarios para la validación del wrapper. `ligand.smiles` se sustituye para cada fila y `protein.msa` se establece según el flag. La plantilla usa el `max_distance` que figura en el archivo si está presente. El lanzador exige `--input-csv`, `--template`, `--run-id` y `--msa-cache-dir`. Por defecto usa `--boltz-conda-env boltz2`, `--msa-mode auto`, URL ColabFold, cuatro GPUs, 0 MB de mínimo y radio 8 Å. `--gpu-ids`, `--msa-path`, `--receptor-pdbqt` y `--pocket-center` son opcionales. `--validate-only` valida sin lanzar inferencia. La CLI Boltz nativa dispone de ejemplos propios de entidades y complejos en `drug-repurposing/examples/`. El wrapper del pipeline usa la forma de una proteína y un ligando para afinidad.

## CommercialAnalogSearch

El YAML se consume en la API con `load_search_config`. Todos los campos de `SearchConfig` son opcionales. La CLI construye su configuración a partir de flags y no ofrece `--config`.

| Clave YAML | Default de API | Efecto |
| --- | --- | --- |
| `mode` | fallback | fallback, fixed o topk. |
| `threshold`, `fallback_thresholds` | .80, [.75, .70] | Umbral inicial y descensos sucesivos. En fallback se detiene al encontrar resultados. |
| `max_results` | null | Tope opcional por consulta. |
| `all_above_minimum` | false | Busca directamente desde el mínimo en fallback. |
| `n_workers`, `disk_chunk_size`, `top_k` | 1, 100000, 20 | Procesos, tamaño de bloque y vecinos solicitados. |
| `fingerprint.kind`, `radius`, `n_bits`, `min_path`, `max_path` | morgan, 2, 2048, 1, 7 | Tipo morgan o rdkit y parámetros. Deben corresponder al índice. |

La CLI `search` usa fallback .80 → .75 → .70 por defecto. `compare` usa topk, con `top_k=20` y `threshold=.50` para fixed. `config/providers/enamine.yaml` describe el proveedor; la CLI y el lector nativo usan su implementación registrada en Python. Editar ese fichero descriptivo no cambia el lector. La CLI acepta `COMMERCIAL_SEARCH_LOCAL_CACHE` para caché y `COMMERCIAL_SEARCH_SCRATCH` para espacio temporal de indexación.

## admet_ai_custom

`predict_csv.py` no lee YAML. `--input` es obligatorio y puede ser ruta de CSV o un nombre que exista en el directorio de entrada del repo. `--output-dir` apunta a `results/` del repo por defecto, `--smiles-column` se detecta si se omite y `--batch-size` vale 64. `ADMETModel` recibe sus ajustes como argumentos Python. Sus resultados son anotaciones de predicción, mientras que los umbrales de Tox21 están en MolecularFilters.

## Modos de comprobación y recuperación V2

`--dry-run` sólo planifica. `--preflight` ejecuta comprobaciones ligeras de importación para los puntos de entrada distribuidos, con el directorio, entorno de ejecución y variables de la herramienta. PockLigGPT antepone el repositorio configurado al `PYTHONPATH` del hijo y conserva las rutas aportadas por el perfil y por el proceso padre. Los lanzadores de repurposing y Boltz resuelven `src/` en sus procesos. El preflight de un punto de entrada personalizado depende del contrato de ese punto de entrada.

`--resume` conserva la política de reanudación existente. `--retry-failed` requiere `--resume` y un YAML V2. La comprobación de identidad admite explícitamente la transición de integración desde `df777f6` cuando coinciden la configuración y las demás huellas. Los cambios de código o de versión ajenos a esa revisión, los cambios de entradas y parámetros y los resultados completados corruptos siguen bloqueando el reintento.


### Selección del perfil desde la CLI

En V2, `--infrastructure RUTA` prevalece sobre `infrastructure` del YAML del experimento para el plan, el preflight, la ejecución y la reanudación. Resuelva `RUTA` desde el directorio de trabajo. Las referencias internas siguen resolviéndose desde el YAML del perfil seleccionado.

El manifiesto compara la ruta absoluta resuelta y los valores efectivos del perfil. Especifique el mismo perfil al reanudar, también con `--retry-failed`. Los experimentos legacy siguen seleccionando su infraestructura mediante `--tools-config`.
