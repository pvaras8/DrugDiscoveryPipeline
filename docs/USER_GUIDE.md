# Manual de usuario de AI_Drug_Discovery

> Para experimentos nuevos use [la referencia rápida V2](QUICK_REFERENCE.md). Esta página conserva las interfaces nativas y los recorridos de compatibilidad.

Este manual utiliza DYRK1A y el receptor preparado de 6EIF. Las moléculas CSV de ejemplo sirven para comprobar interfaces. Una fila de ejemplo puede quedar fuera del protocolo y una tabla vacía puede ser un resultado válido.

| Estado | Qué se comprobó |
| --- | --- |
| Verificado localmente | Carga de configuraciones y planes del orquestador, filtros fisicoquímicos y Tox21 con modelos incluidos, búsqueda en el índice local de Enamine, secuencia y contactos de la plantilla Boltz-2 mediante `--validate-only`. |
| Implementado con recursos externos | Inferencia PockLigGPT, docking Vina, SVR sobre poses, predicción Boltz-2 y campañas integradas. La auditoría no ejecutó esos cálculos. ADMET-AI tiene una CLI independiente con pruebas de CSV que usaron un modelo simulado. |
| Pendiente | Selección automática por diversidad, stock en tiempo real y automatización de compras. El equipo realiza la revisión comercial manualmente. |

**Comprobaciones de los ejemplos.** Se validaron los archivos incluidos y los siete planes integrados. Los tutoriales de filtros fisicoquímicos y Tox21 aceptaron las tres moléculas del CSV común. La búsqueda Enamine con una consulta devolvió tres estructuras distintas en la comparación de dos huellas. También se comprobó el ranking didáctico y se regeneró la plantilla Boltz de 6EIF con los mismos contactos.

## Preparación común

Use Bash o Zsh con Conda en `PATH`. Ejecute este bloque **desde la raíz de DrugDiscoveryPipeline**. Los otros cinco repositorios deben estar al mismo nivel. Es el único bloque compartido que necesita ejecutar antes de un tutorial. Cada tutorial indica sus propias entradas. Si abre otra terminal, ejecute el bloque de nuevo.

```bash
export D="$PWD"
export WS="$(cd "$D/.." && pwd)"
export U="$D/runs/user_guide_inputs"
export OUT="$D/runs/user_guide"
export REC="$WS/drug-repurposing/pdbs/6eif_receptor_prepared.pdbqt"
export COMMERCIAL_INDEX_ROOT="$WS/CommercialAnalogSearch/indices"
export DYRK1A_VINA_CONFIG="$U/vina_svr.json"
mkdir -p "$U" "$OUT"

cat > "$U/molecules.csv" <<'CSV'
molecule_id,SMILES
DB01050,CC(C)Cc1ccc(C(C)C(=O)O)cc1
DB00571,CC(C)NCC(O)COc1cccc2ccccc12
DB00564,NC(=O)N1c2ccccc2C=Cc2ccccc21
CSV

pipeline() {
  (cd "$D" && conda run --no-capture-output -n drug_discovery_pipeline \
    python run_pipeline.py --tools-config "$U/tools.yaml" --runs-root "$OUT" "$@")
}
```

`molecule_id` identifica una estructura y debe ser único. `SMILES` lleva mayúsculas para el orquestador y MolecularFilters. Las CLI nativas de screening aceptan también `smiles`. Use un CSV UTF‑8 con comas. Las rutas de trabajo del manual y los archivos creados por los comandos quedan bajo `runs/`.

### Entornos y archivos externos

Use estos nombres o adapte los comandos y `tools.yaml`. Ejecute sólo las instalaciones de los tutoriales que vaya a usar. Los comandos de instalación requieren acceso a los canales o a los paquetes de su centro.

```bash
cd "$D"
conda env create -f environment.yml
conda env create -f "$WS/MolecularFilters/environment.yml"
(cd "$WS/PockLigGPT_official" && conda env create -f environment.yml)
conda create -n commercial_search python=3.11 pip
conda run -n commercial_search python -m pip install -e "$WS/CommercialAnalogSearch"
conda create -n admet_ai python=3.11 pip
conda run -n admet_ai python -m pip install -e "$WS/admet_ai_custom"
```

Para `repurposing_full` aprovisione Python 3.11, PyYAML, RDKit, Meeko, Vina y sus dependencias. Para `boltz2` use el checkout local de `drug-repurposing` y sus dependencias CUDA en un nodo compatible, con recursos y pesos de Boltz disponibles para esa instalación. El entorno de afinidad `pockliggpt_affinity_svr`, Open Babel y los pesos de SVR pertenecen al proyecto externo del predictor. PockLigGPT necesita sus propios pesos base, PPO, tokenizer, semillas y condicionamiento.

```bash
conda create -n repurposing_full -c conda-forge python=3.11 pip rdkit pyyaml gemmi
conda run -n repurposing_full python -m pip install 'meeko>=0.7.1' 'vina>=1.2.5'
# En un nodo Linux con CUDA compatible y el entorno de software correspondiente:
conda create -n boltz2 python=3.11 pip
conda run -n boltz2 python -m pip install -e "$WS/drug-repurposing"
```

### Infraestructura de los tutoriales integrados

Cree `tools.yaml` una vez. Los tutoriales de componentes tienen sus propios comandos y pueden prescindir de este archivo.

```bash
cat > "$U/tools.yaml" <<'YAML'
execution:
  mechanism: conda_run
  conda_executable: conda
tools:
  molecular_filters:
    repository: ${WS}/MolecularFilters
    environment: molecular_filters
    entrypoint: run_filters.py
    environment_variables: {}
  drug_repurposing:
    repository: ${WS}/drug-repurposing
    environment: repurposing_full
    entrypoint: run_docking.py
    environment_variables: {}
  commercial_search:
    repository: ${WS}/CommercialAnalogSearch
    environment: commercial_search
    entrypoint: commercial-search
    environment_variables: {}
  pockliggpt_generate:
    repository: ${WS}/PockLigGPT_official
    environment: pockliggpt
    entrypoint: scripts/generate_multi_checkpoint.py
    environment_variables: {}
  pockliggpt_train:
    repository: ${WS}/PockLigGPT_official
    environment: pockliggpt
    entrypoint: scripts/run_rl_pipeline.py
    environment_variables: {}
paths:
  commercial_index_root: ${COMMERCIAL_INDEX_ROOT}
  commercial_local_cache: ${U}/commercial_cache
  boltz_msa_cache: ${U}/boltz_msa_cache
resources:
  commercial_cpus: 1
YAML
```

`repository` fija el directorio de trabajo, `entrypoint` el script o comando y `environment` el entorno Conda. `environment_variables` admite variables adicionales para esa herramienta. Si usa `executable` con una ruta absoluta a un Python o CLI, el lanzador invoca directamente ese ejecutable. `mechanism` se registra en la configuración efectiva y `conda_executable` identifica el Conda que se llama. Los cachés retienen copias locales de índices y alineamientos. `commercial_cpus` es el valor de reserva cuando el experimento no fija `cpus`. Para un entorno HPC cambie las rutas y nombres de entorno de este archivo.

En los tutoriales integrados, `--dry-run` muestra el plan, `--preflight` comprueba recursos visibles y la invocación sin esos flags ejecuta el run. `--resume` intenta reutilizar resultados con identidad compatible. Use un `run_id` distinto si cambia entradas o protocolo. Un PPO o una generación parcialmente escritos pueden requerir otro ID. En esta máquina el preflight de screening encontró un bloqueo de Conda para `repurposing_full`.

## 1. Generar moléculas con PockLigGPT

**Qué hace y cuándo usarlo.** Muestrea ligandos condicionados por el bolsillo. Use un checkpoint PPO cuando quiera explorar un bolsillo con un modelo ya entrenado. Para comparar o combinar épocas use la campaña multickpt del tutorial 13.

**Entradas.** Prepare un checkpoint base con arquitectura y pesos, los pesos PPO de DYRK1A, el vocabulario correspondiente y el par de archivos de condicionamiento. El checkout contiene `conditioning/pocket_str_dyrk1a.txt` y `conditioning/pocket_dyrk1a.npy`. Los pesos base y PPO deben venir de una ejecución compatible. El CSV semilla sólo necesita la columna indicada en `seed_smiles_column`. Ejemplo completo pequeño de formato, que puede guardar en lugar de la biblioteca de semillas si verifica que genera prompts válidos con el tokenizer:

```csv
smiles
CC(C)Cc1ccc(C(C)C(=O)O)cc1
CC(C)NCC(O)COc1cccc2ccccc12
```

**YAML y comando.** Guarde este archivo y use la ruta de su checkpoint PPO en `PPO_WEIGHTS`. El YAML usa el CSV semilla ZINC de la instalación original. Las rutas internas se resuelven desde PockLigGPT.

```bash
cat > "$U/inference.yaml" <<'YAML'
# YAML nativo de inferencia. Las rutas relativas se resuelven desde PockLigGPT_official.
model:
  base_checkpoint_path: checkpoints/ckpt_zink_chembl_cross_sequence_add.pt  # Arquitectura model_args y pesos base compatibles.
  # Para inference.py directo use --checkpoint con pesos PPO DYRK1A; en multickpt el CSV elige los pesos.
tokenizer:
  meta_path: datasets/tokenizer/meta_chembl_db_aa_2_proto4.pkl  # Vocabulario correspondiente a los pesos.
conditioning:
  enabled: true  # La inferencia pocket-conditioned fuerza true.
  pocket_str_path: conditioning/pocket_str_dyrk1a.txt  # Tokens de aminoácidos del bolsillo.
  pocket_emb_path: conditioning/pocket_dyrk1a.npy  # Embedding por residuo compatible.
  pocket_emb_aa_start: 2  # Offset de alineación; conservar el usado en el entrenamiento.
data:
  seed_smiles_csv: datasets/raw/zinc250k/zinc_250k.csv  # SMILES que inicializan los prompts.
  seed_smiles_column: smiles  # Columna del CSV de semillas.
generation:
  num_ligands: 100  # Cuota para inference.py directo; en multickpt la reemplaza la asignación.
  batch_size: 64  # Tamaño de lote de inferencia.
  seq_length: 156  # Longitud máxima de la secuencia del modelo.
  top_k: 10  # Tokens considerados al muestrear.
  temperature: 0.9  # Controla la distribución de muestreo.
  max_attempt_multiplier: 10  # Límite de intentos relativo a la cuota.
prompt:
  initial_ligand_tokens: 7  # Prefijo de ligando que se toma de la semilla.
system:
  device: auto  # auto, cpu, cuda o cuda:N; en multickpt prevalece el CLI.
  dtype: bfloat16  # float32, float16 o bfloat16; CPU usa float32.
  seed: 42  # Semilla para ejecución directa; en multickpt prevalece el CLI.
output:
  csv_path: experiments/rl/dyrk1a/inference_example.csv  # Destino en ejecución directa.
YAML
export PPO_WEIGHTS="/ruta/absoluta/dyrk1a_ppo.pt"
(cd "$WS/PockLigGPT_official" && conda run -n pockliggpt python inference.py \
  --config "$U/inference.yaml" --checkpoint "$PPO_WEIGHTS" \
  --num-ligands 10 --output "$OUT/dyrk1a_generated.csv")
```

`--checkpoint` suministra los pesos que también admite `model.ppo_checkpoint_path`. El checkpoint base y el tokenizer deben corresponder al mismo modelo. `conditioning.enabled` se fuerza a `true` en inferencia. `pocket_str_path` y `pocket_emb_path` apuntan a secuencia y embedding del mismo bolsillo. `pocket_emb_aa_start` alinea los residuos con los tokens iniciales. `data` identifica el CSV y su columna semilla. `num_ligands` fija el objetivo, `batch_size` el lote, `seq_length` la longitud de secuencia, `top_k` el conjunto de tokens candidatos, `temperature` el muestreo y `max_attempt_multiplier` el límite de intentos por ligando. `initial_ligand_tokens` fija el prefijo del prompt. `device` admite `auto`, `cpu` o CUDA. `dtype` admite `float32`, `float16` y `bfloat16`, con `float32` en CPU. `seed` controla la aleatoriedad y `csv_path` es el destino cuando se omite `--output`.

**Resultados y siguiente paso.** `$OUT/dyrk1a_generated.csv` tiene una columna `SMILES`, con una estructura decodificada por fila. Páselo a filtros o al protocolo completo. MolecularFilters puede asignar IDs y deduplicar. Ante un error de vocabulario, dimensiones de embedding o carga de pesos, verifique que los cuatro artefactos vienen de la misma arquitectura. Si se agotan los intentos, revise los prompts y los pesos antes de ajustar el presupuesto de intentos.

## 2. Aplicar filtros fisicoquímicos

**Qué hace y cuándo usarlo.** Calcula descriptores RDKit y aplica los límites fisicoquímicos del perfil a un CSV antes de scoring costoso. Este modo ejecuta la validación, la deduplicación y las reglas fisicoquímicas.

**Entradas, archivo completo y comando.** Use `$U/molecules.csv` de la preparación común. Si tiene un score previo de docking, puede incluir `Docking` como tercera columna. Este tutorial lo deja desactivado. Los resultados vacíos/ausentes tampoco bloquean la regla nativa cuando está habilitada.

```bash
cat > "$U/physchem.yaml" <<YAML
# Umbrales nativos de MolecularFilters; sólo se activan los filtros de este tutorial.
device: auto  # auto detecta hardware; cpu o gpu fijan el acelerador de Tox21.
filters:
  validation: true  # false omite el rechazo de SMILES inválidos.
  duplicates: true  # false conserva estructuras canónicas duplicadas.
  docking: false  # false omite el corte y el centinela; se siguen usando scores al deduplicar.
  logp: true  # false omite el intervalo de lipofilia.
  qed: true  # false omite el mínimo de QED.
  sas: true  # false omite el máximo de dificultad sintética.
  mw: true  # false omite el máximo de masa molecular.
  hbd: true  # false omite el máximo de donadores de enlace de hidrógeno.
  hba: true  # false omite el máximo de aceptores de enlace de hidrógeno.
  rotatable_bonds: true  # false omite el máximo de enlaces rotables.
  tpsa: true  # false omite el máximo de superficie polar.
  toxicity: false  # false omite inferencia y filtro de Tox21.
  chemist: false  # false omite inferencia y filtro del clasificador químico.
thresholds:
  docking:
    maximum: -6.0  # Rechaza valores más altos; los datos faltantes pasan.
    bad_value: -6.0  # Marca inválido un score cercano a este centinela.
  logp:
    minimum: 1.5  # Incluye el límite inferior.
    maximum: 4.0  # Incluye el límite superior.
  qed:
    minimum: 0.50  # Valores inferiores se descartan.
  sas:
    maximum: 4.0  # Valores superiores se descartan.
  mw:
    maximum: 500  # Valores superiores se descartan en Da.
  hbd:
    maximum: 5  # Valores superiores se descartan.
  hba:
    maximum: 10  # Valores superiores se descartan.
  rotatable_bonds:
    maximum: 10  # Valores superiores se descartan.
  tpsa:
    maximum: 140  # Valores superiores se descartan en Å².
  toxicity:
    maximum: 0.50  # Las 12 probabilidades tienen que ser estrictamente menores.
  chemist:
    minimum: 0.50  # Mínimo inclusivo de probabilidad del clasificador.
models:
  toxicity: $WS/MolecularFilters/models/epoch=19-step=1960-2.ckpt  # Pesos Chemprop de 12 tareas.
  chemist: $WS/MolecularFilters/models/chemist_filter_v2.joblib  # Modelo de clasificación química.
inference:
  batch_size: 256  # Moléculas por lote del modelo Tox21.
  num_workers: 0  # Trabajadores de carga; 0 usa el proceso principal.
  chunk_size: 50000  # Moléculas preparadas por bloque de inferencia.
YAML
(cd "$WS/MolecularFilters" && conda run -n molecular_filters python run_filters.py \
  --config "$U/physchem.yaml" --input-csv "$U/molecules.csv" \
  --output-csv "$OUT/physchem/accepted.csv")
```

Cada flag en `filters` activa su regla. `validation` comprueba SMILES y `duplicates` retiene una fila por SMILES canónico. `docking` usa `maximum` como máximo y `bad_value` como centinela. `logp` permite el intervalo inclusivo entre `minimum` y `maximum`. `qed.minimum` es el mínimo de QED. `sas.maximum`, `mw.maximum`, `hbd.maximum`, `hba.maximum`, `rotatable_bonds.maximum` y `tpsa.maximum` son máximos de dificultad sintética, masa, donadores, aceptores, enlaces rotables y superficie polar. `toxicity.maximum` y `chemist.minimum` se aplican si se activan los respectivos modelos. `device` elige el acelerador del modelo. `models` identifica los dos artefactos y `inference` fija tamaño de lote, número de procesos de carga y tamaño de bloque. Los límites son los del perfil distribuido.

**Resultados.** En `$OUT/physchem/`, `accepted.csv` conserva las columnas de entrada y agrega las siguientes. `accepted_rejected.csv` agrega además `rejection_stage` y `rejection_reasons` para el primer descarte de cada fila. `accepted_summary.csv` informa `stage` y `enabled` y los conteos `input_count`, `accepted_count` y `removed_count`.

| Columna | Significado |
| --- | --- |
| `molecule_id`, `SMILES`, `Canonical_SMILES` | ID, estructura proporcionada y forma canónica isomérica. |
| `Docking` | Energía previa si se suministró. Vacío si no existe. |
| `ValidMol` | RDKit pudo interpretar la estructura. |
| `MW`, `TPSA` | Masa en Da y superficie polar topológica en Å². |
| `LogP_calc`, `LogP`, `LogP_original` | LogP calculado, valor efectivo y valor original si el CSV traía `LogP`. |
| `QED`, `SAS` | Índice de propiedades tipo fármaco y dificultad sintética estimada. |
| `HBD`, `HBA`, `RotatableBonds`, `RingCount`, `HeavyAtomCount` | Conteos de donadores, aceptores, enlaces rotables, anillos y átomos pesados. |

**Siguiente paso y errores.** Use `accepted.csv` para toxicidad o docking. Si hay una sola columna mal leída, revise separador y cabecera. Si faltan todos los aceptados, consulte el resumen y las razones de descarte. Una instalación con error de `SA_Score` requiere el paquete RDKit Contrib incluido en el entorno de filtros.

## 3. Predecir toxicidad Tox21

**Qué hace y cuándo usarlo.** Predice 12 probabilidades Tox21 con Chemprop. Use este tutorial para inspeccionar el perfil Tox21 sin aplicar otros umbrales científicos. Se conserva la validación de SMILES y la deduplicación se desactiva para que pueda inspeccionar filas repetidas.

**Entradas y configuración.** Use el CSV común o el `accepted.csv` del tutorial 2. El checkpoint Tox21 está incluido en MolecularFilters. El override completo usa la combinación recursiva nativa de MolecularFilters con su perfil. Las rutas absolutas evitan ambigüedad cuando el YAML está fuera del repositorio. Guarde y ejecute el siguiente bloque.

```bash
cat > "$U/tox21.yaml" <<YAML
# Umbrales nativos de MolecularFilters; se activan validación y Tox21.
device: cpu  # auto detecta hardware; cpu o gpu fijan el acelerador de Tox21.
filters:
  validation: true  # false omite el rechazo de SMILES inválidos.
  duplicates: false  # false conserva estructuras canónicas duplicadas.
  docking: false  # false omite el corte y el centinela; se siguen usando scores al deduplicar.
  logp: false  # false omite el intervalo de lipofilia.
  qed: false  # false omite el mínimo de QED.
  sas: false  # false omite el máximo de dificultad sintética.
  mw: false  # false omite el máximo de masa molecular.
  hbd: false  # false omite el máximo de donadores de enlace de hidrógeno.
  hba: false  # false omite el máximo de aceptores de enlace de hidrógeno.
  rotatable_bonds: false  # false omite el máximo de enlaces rotables.
  tpsa: false  # false omite el máximo de superficie polar.
  toxicity: true  # false omite inferencia y filtro de Tox21.
  chemist: false  # false omite inferencia y filtro del clasificador químico.
thresholds:
  docking:
    maximum: -6.0  # Rechaza valores más altos; los datos faltantes pasan.
    bad_value: -6.0  # Marca inválido un score cercano a este centinela.
  logp:
    minimum: 1.5  # Incluye el límite inferior.
    maximum: 4.0  # Incluye el límite superior.
  qed:
    minimum: 0.50  # Valores inferiores se descartan.
  sas:
    maximum: 4.0  # Valores superiores se descartan.
  mw:
    maximum: 500  # Valores superiores se descartan en Da.
  hbd:
    maximum: 5  # Valores superiores se descartan.
  hba:
    maximum: 10  # Valores superiores se descartan.
  rotatable_bonds:
    maximum: 10  # Valores superiores se descartan.
  tpsa:
    maximum: 140  # Valores superiores se descartan en Å².
  toxicity:
    maximum: 0.50  # Las 12 probabilidades tienen que ser estrictamente menores.
  chemist:
    minimum: 0.50  # Mínimo inclusivo de probabilidad del clasificador.
models:
  toxicity: $WS/MolecularFilters/models/epoch=19-step=1960-2.ckpt  # Pesos Chemprop de 12 tareas.
  chemist: $WS/MolecularFilters/models/chemist_filter_v2.joblib  # Modelo de clasificación química.
inference:
  batch_size: 256  # Moléculas por lote del modelo Tox21.
  num_workers: 0  # Trabajadores de carga; 0 usa el proceso principal.
  chunk_size: 50000  # Moléculas preparadas por bloque de inferencia.
YAML
(cd "$WS/MolecularFilters" && conda run -n molecular_filters python run_filters.py \
  --config "$U/tox21.yaml" --input-csv "$U/molecules.csv" \
  --output-csv "$OUT/tox21/accepted.csv")
```

Aquí `device: cpu` fija el acelerador. `toxicity.maximum: 0.50` exige que **cada** probabilidad sea menor que 0.50. Los demás flags, umbrales y parámetros tienen el significado del tutorial 2. En esta selección `batch_size` fija moléculas por lote, `num_workers` los trabajadores de carga, y `chunk_size` las moléculas preparadas antes de predecir cada bloque. `models.toxicity` apunta al checkpoint Chemprop y `models.chemist` al artefacto del clasificador que este tutorial deja desactivado.

**Resultados y errores.** En `$OUT/tox21/` encontrará las tres tablas de filtros. Cada columna `ToxProb_` seguida de `NR-AR`, `NR-AR-LBD`, `NR-AhR`, `NR-Aromatase`, `NR-ER`, `NR-ER-LBD`, `NR-PPAR-gamma`, `SR-ARE`, `SR-ATAD5`, `SR-HSE`, `SR-MMP` o `SR-p53` es la probabilidad para ese endpoint. `Toxicity_max` es el peor score, `Toxicity_mean` es la media y `NonToxic_12_Tox21` indica si pasan los doce cortes. Las filas descartadas antes de la predicción pueden carecer de esos valores. Combine aceptadas y rechazadas usando `molecule_id` si necesita revisar todas las predicciones. Use aceptadas como entrada a docking o ADMET-AI. Si falta el checkpoint, revise `models.toxicity`. Ante falta de memoria, reduzca `batch_size` o `chunk_size` sin tocar el umbral.

## 4. Ejecutar únicamente docking

**Qué hace y cuándo usarlo.** Meeko prepara ligandos en PDBQT y Vina busca poses en la caja de 6EIF. Use esta ruta para inspeccionar poses o preparar SVR. Una energía de Vina más negativa favorece la pose dentro de este modelo.

**Entradas y JSON.** Prepare `$U/molecules.csv`, el receptor protonado `$REC` y este JSON. El centro procede del mapa de 6EIF y la caja de 20 Å por eje es el valor nativo por defecto. El perfil conserva los parámetros Vina de referencia y desactiva SVR para aislar docking.

```bash
cat > "$U/vina_only.json" <<'JSON'
{
  "run_vina": true,
  "num_processors": 60,
  "vina_cpu_per_job": 1,
  "exhaustiveness": 8,
  "n_poses": 5,
  "write_n_poses": 5,
  "energy_range": 3.0,
  "fallback_score": -1.0,
  "timeout_seconds": 150,
  "max_mw": 500.0,
  "embed_seed": 42,
  "vina_seed": 12345,
  "affinity": {
    "enabled": false
  },
  "boltz_vina_quantile": 0.25,
  "boltz_num_gpus": 4,
  "boltz_gpu_ids": [
    0,
    1,
    2,
    3
  ],
  "boltz_min_gpu_memory_mb": 0,
  "boltz_msa_mode": "empty",
  "boltz_msa_cache_dir": "",
  "boltz_msa_server_url": "https://api.colabfold.com",
  "boltz_max_molecules": null
}
JSON
(cd "$WS/drug-repurposing" && conda run --no-capture-output -n repurposing_full \
  python run_docking.py --input-csv "$U/molecules.csv" \
  --receptor-ready-pdbqt "$REC" --pocket-center=7.8,17.01,-47.09 \
  --pocket-size=20,20,20 --vina-config "$U/vina_only.json" --no-prompt \
  --limit 2 --runs-root "$OUT" --run-id dyrk1a_docking_only)
```

| Parámetro | Uso |
| --- | --- |
| `run_vina`, `num_processors`, `vina_cpu_per_job` | Ejecuta Vina y fija procesos y hilos por trabajo. Ajuste 60 a las CPU disponibles. `-1` usa detección de CPU en el código nativo. |
| `exhaustiveness`, `n_poses`, `write_n_poses`, `energy_range` | Esfuerzo de búsqueda, número de poses calculadas y escritas y ventana energética en kcal/mol. |
| `fallback_score`, `timeout_seconds`, `max_mw` | Score de fallo, tiempo máximo por candidato y masa máxima en Da. Un fallback se interpreta junto con `docking_status`. |
| `embed_seed`, `vina_seed` | Semillas para conformación inicial y búsqueda Vina. |
| `affinity.enabled` | `false` omite el modelo externo. |
| `boltz_vina_quantile`, `boltz_max_molecules` | Fracción superior del pool y tope posterior si se usa Boltz. `null` permite todos los elegibles. |
| `boltz_num_gpus`, `boltz_gpu_ids`, `boltz_min_gpu_memory_mb` | GPUs solicitadas, IDs lógicos y memoria mínima. |
| `boltz_msa_mode`, `boltz_msa_cache_dir`, `boltz_msa_server_url` | Modo de MSA, caché y servidor si se usa Boltz en modo `auto`. |
| Flags de CLI | `--limit 2` toma las dos primeras filas no vacías. `--no-prompt` evita preguntas. `--runs-root` y `--run-id` fijan la salida. Omitir `--run-boltz` deja Boltz desactivado. |

El JSON nativo también acepta `sf_name` (por defecto `vina`) y `save_every` (cada 25 resultados por defecto). `--receptor-pdb` permite aportar la estructura PDB original para los componentes que la usan.

**Resultados.** Abra `$OUT/dyrk1a_docking_only/output/vina_results.csv`. El directorio `vina_results/` de ese run guarda archivos de poses y `output/final_results.csv` conserva el resultado consolidado. `selected_candidates.csv` queda con cabecera cuando Boltz está desactivado.

| Columnas en `vina_results.csv` | Significado |
| --- | --- |
| `molecule_id`, `drugbank_id`, `smiles` | Identidad, referencia DrugBank si existe y SMILES de entrada. |
| `vina_score`, `docking_status`, `vina_error` | Energía, estado y diagnóstico. |
| `vina_ligand_pdbqt`, `vina_pose_pdbqt` | Rutas al ligando preparado y a las poses, respectivamente. |
| `svr_score`, `selection_score`, `selection_score_method` | Score SVR cuando se calcula y score/método empleado para seleccionar el pool. |
| `pass_to_boltz` | La fila pertenece al pool seleccionado. Su valor debe leerse junto con el estado Boltz real. |
| `median_vina_score`, `median_selection_score` | Mediana de referencia del pool. El primer nombre se conserva por compatibilidad y puede contener la mediana del método efectivo. |
| `last_quartile_threshold`, `selection_quantile_threshold`, `boltz_vina_quantile`, `boltz_selection_limit` | Corte efectivo, su alias, fracción configurada y tope opcional. |

**Siguiente paso y errores.** Pase las filas con `docking_status=completed` y archivos PDBQT existentes a SVR. Si el receptor falla el chequeo de protonación, prepare y verifique el PDBQT antes de continuar. Si Vina falla por timeout o hay moléculas descartadas por masa o preparación, revise `vina_error` y `logs/run.log`.

## 5. Ejecutar únicamente SVR sobre poses existentes

**Qué hace y cuándo usarlo.** Reestima la afinidad a partir de huellas y poses del docking. Use esta opción para puntuar un conjunto de poses ya calculadas. El wrapper Python existe. La CLI de sólo SVR y la importación automática de poses no están implementadas.

**Entradas.** Prepare `vina_results.csv` de un docking previo, el ligando PDBQT, la pose PDBQT por ID, Open Babel y el proyecto externo del predictor con sus modelos. Esta es una entrada mínima completa de ejemplo. Los PDBQT deben existir:

```csv
molecule_id,docking_status,vina_ligand_pdbqt,vina_pose_pdbqt
DB01050,completed,/ruta/poses/DB01050_ligand.pdbqt,/ruta/poses/DB01050_pose.pdbqt
```

**JSON real y comando.** Ajuste `SVR_HOME` a la instalación del predictor. Este archivo sirve también para el screening integrado. El primer bloque sólo escribe configuración. El segundo puntúa las poses de un docking previo. Si dispone de un PDB requerido por el predictor, exporte `SVR_PROTEIN_PDB` con su ruta absoluta.

```bash
export SVR_HOME="/ruta/absoluta/Affinity_Prediction_Model"
cat > "$DYRK1A_VINA_CONFIG" <<JSON
{
  "run_vina": true,
  "num_processors": 60,
  "vina_cpu_per_job": 1,
  "exhaustiveness": 8,
  "n_poses": 5,
  "write_n_poses": 5,
  "energy_range": 3.0,
  "fallback_score": -1.0,
  "timeout_seconds": 150,
  "max_mw": 500.0,
  "embed_seed": 42,
  "vina_seed": 12345,
  "affinity": {
    "enabled": true,
    "model": "svr_fp_pose",
    "conda_env": "pockliggpt_affinity_svr",
    "activation": "conda_run",
    "conda_bin": "conda",
    "project_dir": "$SVR_HOME",
    "script": "$SVR_HOME/predict_affinity.py",
    "svr_model": "checkpoints/svr_affinity_fp_pose_model.joblib",
    "svr_meta": "checkpoints/svr_affinity_fp_pose_metadata.json",
    "score_column": "predicted_affinity_kcal_mol",
    "selection": "min",
    "obabel_bin": "obabel",
    "obabel_conda_env": "pockliggpt_affinity_svr",
    "fallback_to_vina": false,
    "protein_pdb": ""
  },
  "boltz_vina_quantile": 0.25,
  "boltz_num_gpus": 4,
  "boltz_gpu_ids": [0, 1, 2, 3],
  "boltz_min_gpu_memory_mb": 0,
  "boltz_msa_mode": "empty",
  "boltz_msa_cache_dir": "",
  "boltz_msa_server_url": "https://api.colabfold.com",
  "boltz_max_molecules": null
}
JSON
```

Además de los parámetros Vina y Boltz del tutorial 4, `affinity.enabled` activa afinidad. `model` selecciona `svr_fp_pose` en el ejemplo. El wrapper también reconoce `dimenet` y en ese caso se necesitan `protein_pdb` y pesos DimeNet compatibles. `project_dir` es el directorio de trabajo y `script` el predictor. `svr_model` y `svr_meta` son relativos a `project_dir` si se escriben como rutas relativas. `conda_env`, `activation` y `conda_bin` eligen el entorno, el mecanismo (`conda_run` o `source_activate`) y el binario. `obabel_bin` y `obabel_conda_env` identifican Open Babel. `score_column` elige el campo de predicción. `selection` admite `min`, `max` y `first` para varias predicciones por ligando. `num_workers` e `internal_threads` son opcionales y controlan paralelismo. `python_bin` permite elegir el Python del predictor. El pipeline actual mantiene los scores SVR y Vina separados y excluye predicciones SVR ausentes. `fallback_to_vina` figura en el perfil distribuido y no activa sustitución en ese flujo.

```bash
(cd "$WS/drug-repurposing" && PYTHONPATH="$WS/drug-repurposing/src" \
  conda run --no-capture-output -n repurposing_full python - \
  "$OUT/dyrk1a_docking_only/output/vina_results.csv" "$DYRK1A_VINA_CONFIG" \
  "$OUT/dyrk1a_svr_only" "${SVR_PROTEIN_PDB:-}" <<'PY'
import csv
import json
import sys
from pathlib import Path
from repurposing_pipeline.wrappers.svr_affinity_wrapper import (
    run_svr_affinity,
    validate_affinity_cfg,
)

poses, config, output = map(Path, sys.argv[1:4])
affinity = json.loads(config.read_text())["affinity"]
validate_affinity_cfg(affinity)
with poses.open(newline="", encoding="utf-8-sig") as source:
    rows = {row["molecule_id"]: row for row in csv.DictReader(source)}
output.mkdir(parents=True, exist_ok=False)
scores = run_svr_affinity(rows, affinity, output, protein_pdb=sys.argv[4])
print(json.dumps(scores, indent=2))
PY
)
```

**Resultados.** En `$OUT/dyrk1a_svr_only/`, `svr_manifest.csv` contiene `ligand_id` (ID de molécula), `ligand_mol2` (conversión de Open Babel), `vina_pdbqt` (pose) y `protein_pdb` (receptor opcional). `svr_predictions.csv` lo escribe el predictor externo. El wrapper lee `ligand_id` y `predicted_affinity_kcal_mol` con el perfil mostrado. Las demás columnas dependen del predictor instalado. El comando imprime el mapa de scores finitos. Para este modelo, un valor más negativo indica mayor afinidad estimada.

**Siguiente paso y errores.** Use los scores para revisar poses. El protocolo integrado calcula su propia selección previa a Boltz con el mismo predictor. Para pasar un subconjunto manual a Boltz directo, cree un CSV con los IDs seleccionados y sus SMILES de entrada. Un mapa vacío puede indicar que no hubo docking completado o que falló la conversión MOL2. Si el predictor falla, lea `svr_predictor.stderr.log`, compruebe Open Babel y confirme la correspondencia de joblib y metadatos.

## 6. Ejecutar únicamente Boltz-2

**Qué hace y cuándo usarlo.** Predice estructura del complejo y afinidad del ligando para cada SMILES de entrada. Úselo cuando ya decidió qué moléculas quiere enviar a Boltz, sin pasar por el cuantil de Vina/SVR.

**Archivos y YAML completo.** Use `$U/molecules.csv` y el PDBQT de 6EIF para validar esta plantilla. El YAML incluye los 339 residuos y 15 contactos corregidos.

```bash
cat > "$U/boltz_6eif.yaml" <<'YAML'
# Copia comentada de la plantilla corregida de drug-repurposing para DYRK1A.
version: 1  # Versión del formato de entrada Boltz.
sequences:  # El wrapper requiere una proteína y el ligando en la segunda posición.
- protein:
    id: A  # Cadena de proteína que referencian los contactos.
    sequence: VYNDGYDDDNYDYIVKNGEKWMDRYEIDSLIGKGSFGQVVKAYDRVEQEWVAIKIIKNKKAFLNQAQIEVRLLELMNKHDTEMKYYIVHLKRHFMFRNHLCLVFEMLSYNLYDLLRNTNFRGVSLNLTRKFAQQMCTALLFLATPELSIIHCDLKPENILLCNPKRSAIKIVDFGSSCQLGQRIYQYIQSRFYRSPEVLLGMPYDLAIDMWSLGCILVEMHTGEPLFSGANEVDQMNKIVEVLGIPPAHILDQAPKARKFFEKLPDGTWNLKTYKPPGTRKLHNILGVETGGPGGRRAGESGHTVADYLKFKDLILRMLDYDPKTRIQPYYALQHSFFK
    msa: empty  # El wrapper aplica --msa-mode al lanzar predicciones.
- ligand:
    id: L  # Identificador del ligando para bolsillo y afinidad.
    smiles: C  # Marcador que el wrapper sustituye por el SMILES de cada fila.
constraints:
- pocket:
    binder: L
    contacts:  # Posiciones de secuencia desde 1, calculadas con radio de 8 Å.
    - - A
      - 160
    - - A
      - 31
    - - A
      - 39
    - - A
      - 108
    - - A
      - 52
    - - A
      - 107
    - - A
      - 110
    - - A
      - 172
    - - A
      - 106
    - - A
      - 32
    - - A
      - 109
    - - A
      - 157
    - - A
      - 105
    - - A
      - 40
    - - A
      - 104
    max_distance: 6
    force: true
properties:  # Solicita la predicción de afinidad del ligando L.
- affinity:
    binder: L
YAML
(cd "$WS/drug-repurposing" && conda run --no-capture-output -n boltz2 \
  python run_boltz_only.py --input-csv "$U/molecules.csv" \
  --template "$U/boltz_6eif.yaml" --receptor-pdbqt "$REC" \
  --pocket-center=7.8,17.01,-47.09 --pocket-radius 8 \
  --msa-mode empty --msa-cache-dir "$U/boltz_msa_cache" --num-gpus 1 \
  --boltz-conda-env boltz2 --runs-root "$OUT" --run-id dyrk1a_boltz_only \
  --validate-only)
```

Para predecir, repita la invocación quitando `--validate-only`. Para validar sin instalar Boltz, puede sustituir el primer `-n boltz2` por `-n molecular_filters`.

`version` fija el formato. `sequences` contiene una proteína y un ligando en segunda posición. `protein.id` y `ligand.id` enlazan los componentes. `sequence` debe coincidir con la cadena del receptor. El wrapper sustituye `ligand.smiles` por cada SMILES. `contacts` usa pares de cadena y posición de secuencia desde 1. `max_distance` es la distancia especificada en la restricción y `force` activa su imposición. El radio de 8 Å se usa al construir y verificar la lista de contactos. `properties.affinity.binder` elige qué ligando recibe predicción de afinidad.

`--msa-mode empty` usa una secuencia, `auto` busca en caché y puede consultar ColabFold, y `local` exige `--msa-path` con un A3M o caché compatible. `--msa-server-url` cambia el servidor de `auto`. `--num-gpus` solicita GPUs visibles y `--gpu-ids` permite decir cuáles. `--min-gpu-memory-mb` exige una memoria mínima. `--boltz-conda-env` ejecuta Boltz en ese entorno. `--runs-root` y `--run-id` fijan la salida. El wrapper requiere `--msa-cache-dir` aun en el ejemplo `empty`.

**Resultados.** `$OUT/dyrk1a_boltz_only/output/boltz_only_results.csv` contiene:

| Columna | Lectura |
| --- | --- |
| `molecule_id`, `smiles` | Identidad y estructura de la fila. |
| `boltz_affinity_pred_value` | Afinidad predicha en escala logarítmica de IC50 en µM. |
| `boltz_affinity_probability_binary` | Probabilidad estimada de pertenecer a la clase de unión. |
| `boltz_status`, `boltz_error` | Estado y diagnóstico de inferencia. |
| `passes_usual_protocol` | La predicción cumple afinidad < 0 y probabilidad ≥ 0.45. |
| `final_score`, `final_rank` | `B * (6 - A)` y puesto decreciente para las filas que pasan. |

**Siguiente paso y errores.** Revise fallos y filtre `passes_usual_protocol` para una shortlist de Boltz directo. Una discrepancia de secuencia o contactos requiere regenerar la plantilla para el receptor y centro correctos. Si falla `local`, compruebe que la primera secuencia del A3M coincide con la del receptor. Ante errores de GPU, verifique CUDA, visibilidad y pesos. Una repetición con el mismo ID exige entradas compatibles.

## 7. Ejecutar ADMET-AI

**Qué hace y cuándo usarlo.** Predice propiedades de absorción, distribución, metabolismo, excreción y toxicidad y añade descriptores fisicoquímicos. Úselo para caracterización adicional después de filtros o sobre cualquier CSV. Esta CLI independiente carece de YAML/JSON y el orquestador carece de adaptador para ella.

**Entradas y comando.** Use el CSV común completo, o sustituya `--input` por `$OUT/physchem/accepted.csv`. El paquete del checkout aporta modelos y datos de referencia. El CLI reconoce `--input` (obligatorio), `--smiles-column` (detección si se omite), `--output-dir` (por defecto `results/` del repositorio) y `--batch-size` (64).

```bash
(cd "$WS/admet_ai_custom" && conda run --no-capture-output -n admet_ai \
  python predict_csv.py --input "$U/molecules.csv" --smiles-column SMILES \
  --output-dir "$OUT/admet" --batch-size 64)
```

**Resultados.** Se guarda un subdirectorio con el nombre del archivo y fecha/hora. `predictions.csv` conserva las columnas originales y agrega `ADMET_<propiedad>`. `predictions_admet_only.csv` conserva `SMILES` y, si existía en el CSV original, `ID`, además de las predicciones. Use el CSV completo para mantener `molecule_id`. `invalid_smiles.csv` conserva las columnas de entrada y agrega `row_number` (línea del CSV con cabecera contada) y `reason`. `summary.json` cuenta válidas, inválidas, fallos y predicciones. Un valor ausente debe interpretarse junto al resumen y al log.

| Familia de columnas `ADMET_*` | Interpretación |
| --- | --- |
| `molecular_weight`, `logP`, `hydrogen_bond_acceptors`, `hydrogen_bond_donors`, `stereo_centers`, `tpsa`, `QED` | Masa, lipofilia, conteos químicos, superficie polar y QED calculados. |
| `Lipinski`, `PAINS_alert`, `BRENK_alert`, `NIH_alert` | Conteo de reglas Lipinski satisfechas (0–4) y número de alertas estructurales de cada colección. |
| `AMES`, `ClinTox`, `DILI`, `hERG`, `Carcinogens_Lagunin`, `Skin_Reaction` y `NR-*`/`SR-*` | Predicciones de clasificación para mutagenicidad, toxicidad clínica, lesión hepática, hERG, carcinogenicidad, reacción cutánea y endpoints Tox21. |
| `BBB_Martins`, `Bioavailability_Ma`, `HIA_Hou`, `PAMPA_NCATS`, `Pgp_Broccatelli` y `CYP*` | Clasificación de barrera hematoencefálica, biodisponibilidad, absorción intestinal, permeabilidad, P-gp y tareas CYP. `Substrate` identifica las tareas de sustrato. |
| `Caco2_Wang`, `Clearance_Hepatocyte_AZ`, `Clearance_Microsome_AZ`, `Half_Life_Obach`, `HydrationFreeEnergy_FreeSolv` | Predicciones de regresión para permeabilidad, aclaramiento, vida media y energía libre de hidratación. |
| `LD50_Zhu`, `Lipophilicity_AstraZeneca`, `PPBR_AZ`, `Solubility_AqSolDB`, `VDss_Lombardo` | Predicciones de regresión para toxicidad aguda, lipofilia, unión a proteínas, solubilidad y volumen de distribución. |
| Columnas con sufijo `_drugbank_approved_percentile` | Posición de la propiedad frente a la distribución de referencia, de 0 a 100. |

Los nombres identifican el endpoint de cada modelo. Interprete escala y unidades según el endpoint del conjunto usado para entrenar el modelo. Si el CSV ya tiene una columna de predicción con el mismo nombre, el exportador repite el prefijo `ADMET_` hasta evitar la colisión.

**Siguiente paso y errores.** Cruce estas anotaciones por `molecule_id` con el ranking. Si el modelo no carga, confirme la versión de Chemprop y la presencia de los recursos del paquete, en especial los pesos `.pt`. Para fallos de memoria, disminuya `--batch-size`. Revise las filas inválidas antes de tratar un vacío como una predicción.

## 8. Ejecutar el protocolo completo de evaluación molecular

**Qué hace y cuándo usarlo.** Criba SMILES con MolecularFilters, ejecuta Vina, usa las predicciones SVR para seleccionar el cuantil y envía los elegibles a Boltz-2. Luego clasifica los que pasan. Úselo para evaluar un CSV existente con el mismo protocolo que se aplica a candidatos generados o comerciales.

**Archivos y YAML completo.** Use `$U/molecules.csv`, `tools.yaml`, el receptor 6EIF, los modelos incluidos de filtros, el JSON SVR del tutorial 5 y Boltz. Se aplica el YAML nativo de MolecularFilters con todos los filtros activos, incluidos Tox21 y el clasificador químico. Sus parámetros y valores son los de los tutoriales 2 y 3 con todos los flags en `true` y `device: auto`. Guarde y ejecute el siguiente bloque.

```bash
cat > "$U/evaluate.yaml" <<'YAML'
run_id: dyrk1a_evaluate
start_from: evaluate
input_csv: ${U}/molecules.csv
receptor_pdbqt: ${REC}
receptor_pdb: null
vina_config: ${DYRK1A_VINA_CONFIG}
pocket:
  center: [7.80, 17.01, -47.09]
  size: [20, 20, 20]
evaluation:
  run_boltz: true
  boltz_environment: boltz2
  boltz_msa_mode: empty
  boltz_max_molecules: null
YAML
pipeline --config "$U/evaluate.yaml" --dry-run
pipeline --config "$U/evaluate.yaml" --preflight
pipeline --config "$U/evaluate.yaml"
```

`run_id` identifica un directorio nuevo. `start_from: evaluate` usa el CSV y termina en revisión. `input_csv` fija la biblioteca, `receptor_pdbqt` es la estructura preparada y `receptor_pdb` el PDB original opcional. `center` y `size` son tripletas en Å. `vina_config` apunta al JSON real anterior. `molecular_filters_config` es un override opcional. `run_boltz` activa Boltz, `boltz_environment` elige su entorno, `boltz_msa_mode` establece la preparación del alineamiento y `boltz_max_molecules` pone el tope posterior al cuantil si se indica un entero positivo. `evaluation.boltz_vina_quantile` puede sobrescribir el cuantil del JSON. `boltz_msa_path` se necesita en `local`. `allow_non_protonated_receptor` existe como excepción explícita a la comprobación de protonación. Las rutas del YAML aceptan variables exportadas.

**Resultados.** En `$OUT/dyrk1a_evaluate/`, `01_filtering/` contiene aceptados, descartes y resumen. `02_original_evaluation/output/` reúne Vina, evaluación y ranking. Revise `summary.json` y `logs/` antes de usar `final/candidates_for_chemist.csv`. El CSV final para el químico añade `checkpoint_provenance` (procedencia, vacía si no hubo generación), `approved` y `comments`. Los CSV con cabecera y sin filas son posibles.

Además de las columnas de identidad, docking y Boltz ya descritas, en `final_results.csv` y `selected_candidates.csv` aparecen:

| Columnas | Significado |
| --- | --- |
| `dataset`, `canonical_smiles`, `ligand_prep_status` | Biblioteca de origen si se informó, forma canónica y estado de preparación. |
| `status`, `error` | Estado global (`completed`, `filtered` o `failed`) y motivo. |
| `svr_affinity_status`, `svr_error`, `svr_score` | Éxito de la predicción SVR, motivo de fallo y valor finito cuando existe. |
| `selection_score`, `selection_score_method` | Score usado antes de Boltz y método homogéneo `svr` o `vina`. |
| `pIC50`, `boltz_score`, `boltz_rank`, `final_score`, `final_rank` | `6 - A`, score Boltz, ranking Boltz y sus valores finales. Para una diana el ranking final usa el score Boltz. |
| Metadatos de entrada y `input__*` | Se conservan columnas de entrada. Las que colisionan con campos calculados pueden aparecer con prefijo. |

`svr_diagnostics.csv` añade a la identidad, estados y scores las columnas `svr_eligible_count`, `svr_success_count`, `svr_failure_count` y `svr_coverage_percent`, totales y cobertura del pool de SVR. Los logs del predictor ayudan a investigar exclusiones. Si se detiene por entorno ausente, revise `tools.yaml`. Si preflight señala el script o pesos de afinidad, configure las rutas externas. Si hay un número de GPUs distinto en el nodo, ajuste los recursos en el JSON sin cambiar el cuantil de screening.

## 9. Seleccionar los mejores candidatos

**Qué hace y cuándo usarlo.** Selecciona predicciones Boltz completadas con afinidad `A < 0` y probabilidad `B >= 0.45`. Para una diana usa `B * (6 - A)` y desempata por `molecule_id`. Sirve para releer un CSV nativo existente. El protocolo integrado aplica automáticamente esta regla. No hay un YAML de ranking aislado, y la selección por diversidad estructural está pendiente.

**Entrada completa y comando.** Use su `final_results.csv` o cree este CSV didáctico. Los valores son ilustrativos, no mediciones de 6EIF.

```bash
cat > "$U/ranking_input.csv" <<'CSV'
molecule_id,smiles,status,boltz_status,boltz_affinity_pred_value,boltz_affinity_probability_binary
DB01050,CC(C)Cc1ccc(C(C)C(=O)O)cc1,completed,completed,-0.6,0.70
DB00571,CC(C)NCC(O)COc1cccc2ccccc12,filtered,completed,0.2,0.60
CSV
(cd "$WS/drug-repurposing" && PYTHONPATH="$WS/drug-repurposing/src" \
  conda run --no-capture-output -n repurposing_full python - \
  "$U/ranking_input.csv" "$OUT/ranked_candidates.csv" <<'PY'
import csv
import sys
from pathlib import Path
from repurposing_pipeline.io import write_selected_candidates
from repurposing_pipeline.ranking import apply_ranking

with open(sys.argv[1], newline="", encoding="utf-8-sig") as source:
    rows = apply_ranking(list(csv.DictReader(source)))
write_selected_candidates(rows, Path(sys.argv[2]))
PY
)
```

**Resultados y errores.** `ranked_candidates.csv` conserva identidad, estructura, estados y campos `pIC50`, `boltz_score`, `boltz_rank`, `final_score` y `final_rank`. En el ejemplo sólo pasa `DB01050`, con score 4.62. Un estado global distinto de `completed` impide la exportación como seleccionado aunque haya valores Boltz. Compruebe los nombres de columnas y valores numéricos si sólo sale la cabecera. La ruta comercial aprobada requiere un experimento de origen y su CSV para el químico. Para una búsqueda independiente, pase `ranked_candidates.csv` como `--input` de `compare`.

## 10. Buscar análogos en Enamine

**Qué hace y cuándo usarlo.** Recupera moléculas semejantes a cada consulta de un índice local. `compare` busca con Morgan y RDKit Path, une coincidencias por consulta, proveedor e ID de catálogo, y puntúa la unión con ambas huellas. Use la búsqueda después de seleccionar candidatos o directamente desde una molécula conocida.

**Entrada completa, índices y comando.** Use los índices existentes para Morgan (radio 2, 2048 bits) y RDKit Path (caminos 1–7, 2048 bits). `COMMERCIAL_INDEX_ROOT` apunta en la preparación a la muestra local de 10 000 registros por huella. Para una campaña real apunte al índice provisionado de producción.

```bash
cat > "$U/enamine_query.csv" <<'CSV'
molecule_id,SMILES
REF_DB01050,CC(C)Cc1ccc(C(C)C(=O)O)cc1
CSV
(cd "$WS/CommercialAnalogSearch" && conda run -n commercial_search commercial-search compare \
  --input "$U/enamine_query.csv" --providers enamine --index-root "$COMMERCIAL_INDEX_ROOT" \
  --mode topk --top-k 2 --threshold 0.5 --cpus 1 --chunk-size 100000 \
  --output "$OUT/enamine_search")
```

`--input` admite CSV o Excel. `--providers` selecciona el proveedor registrado, Enamine. `--index-root` y `--local-cache` eligen el índice y una caché local opcional. `--mode topk` utiliza `--top-k` por huella. La unión puede superar ese número. `fixed` usa `--threshold` como mínimo y omite la cuota top-k. `--cpus` admite 1–64 y `--chunk-size` un mínimo de 10 000 huellas por bloque. `--output` fija el directorio. La CLI recibe flags. Para el YAML real, use el siguiente modo de una huella por API, que también exporta evidencia de catálogo.

```bash
cat > "$U/enamine_api.yaml" <<'YAML'
# SearchConfig para load_search_config(...). La CLI compare/search recibe flags.
mode: topk  # topk, fixed o fallback.
threshold: 0.80  # Mínimo Tanimoto en fixed; primer umbral en fallback.
fallback_thresholds: [0.75, 0.70]  # Usados en fallback; ajustar para que desciendan desde threshold.
max_results: null  # null evita un tope adicional de resultados.
all_above_minimum: false  # true usa el menor umbral en fallback.
n_workers: 1  # Número de procesos.
disk_chunk_size: 100000  # Huellas por bloque.
top_k: 20  # Número de vecinos solicitados en topk.
fingerprint:
  kind: morgan  # morgan o rdkit; el índice debe corresponder al tipo y parámetros.
  radius: 2  # Radio de Morgan.
  n_bits: 2048  # Longitud de la huella.
  min_path: 1  # Longitud mínima de caminos para rdkit.
  max_path: 7  # Longitud máxima de caminos para rdkit.
YAML
(cd "$WS/CommercialAnalogSearch" && conda run --no-capture-output -n commercial_search \
  python - "$U/enamine_query.csv" "$U/enamine_api.yaml" "$COMMERCIAL_INDEX_ROOT" \
  "$OUT/enamine_catalogue" <<'PY'
import sys
from pathlib import Path
from commercial_analog_search.config import load_search_config
from commercial_analog_search.service import CommercialAnalogSearch

query, config, indices, destination = map(Path, sys.argv[1:])
service = CommercialAnalogSearch(indices, load_search_config(config))
print(service.search_file(query, ["enamine"], destination))
PY
)
```

En el YAML, `mode` admite `topk`, `fixed` y `fallback`. `fallback_thresholds` es la secuencia de umbrales de reserva tras `threshold` y `all_above_minimum` permite buscar desde el menor umbral. `max_results` limita coincidencias por consulta o queda ilimitado con `null`. `n_workers`, `disk_chunk_size` y `top_k` equivalen a procesos, bloque y cuota. `fingerprint.kind` elige `morgan` o `rdkit`. `radius` sólo afecta a Morgan, `min_path` y `max_path` a RDKit Path, y `n_bits` a ambas. Cada huella debe coincidir con su índice.

**Resultados y significado de columnas.** En `$OUT/enamine_search/`, `fingerprint_comparison.csv` contiene:

| Columnas | Significado |
| --- | --- |
| `candidate_id`, `query_molecule_id`, `query_smiles` | ID CAS del pool conjunto, ID y estructura de la consulta. |
| `catalog_id`, `provider`, `product_url` | Referencia comercial, proveedor y enlace cuando lo aporta el catálogo. |
| `analogue_smiles`, `canonical_smiles` | Representación del catálogo y estructura normalizada. |
| `morgan_tanimoto`, `rdkit_path_tanimoto` | Similitudes Tanimoto de 0 a 1. |
| `morgan_rank`, `rdkit_path_rank` | Orden dentro de la unión para cada huella y consulta. |
| `morgan_max_similarity`, `rdkit_path_max_similarity` | Máxima similitud de la consulta para cada huella en la unión. |

`pipeline_input.csv` tiene `SMILES` normalizado y `molecule_id` CAS. Los subdirectorios `morgan/` y `rdkit/` guardan tablas por huella. La API YAML guarda tablas equivalentes de una huella en `$OUT/enamine_catalogue/`. Sus IDs son locales a esa exportación y se cruzan dentro de ella.

| Archivo de una huella | Columnas |
| --- | --- |
| `commercial_matches.csv` | `query_molecule_id` y `query_smiles` identifican la consulta. `query_rank` trae su rango de entrada si se suministró. `analogue_id` y `analogue_smiles` identifican el análogo. `provider`, `catalog_id`, `catalog_version` y `product_url` identifican el registro. `similarity` es Tanimoto, `similarity_threshold` el umbral aplicado, `similarity_rank` su orden, `max_similarity` el máximo de la consulta e `is_best_match` marca el primero. `availability_status` describe el listado histórico y `search_status` distingue coincidencia, ausencia y fallo de infraestructura. `query_property__*` conserva metadatos de entrada. |
| `commercial_mapping.csv` | `candidate_id`, `canonical_smiles`, `query_molecule_id`, `provider` y `catalog_id` conectan consulta, estructura deduplicada y registro comercial. |
| `query_summary.csv` | `query_molecule_id`, `query_smiles`, `analogue_count`, similitudes `max_similarity`, `mean_similarity`, `median_similarity` y `min_similarity`, `fingerprint`, `threshold_used`, `search_mode`, `status` y `elapsed_seconds` resumen cada consulta. |
| `search_log.csv` | `molecule_id`, `provider`, `status`, `matches`, `elapsed_seconds` y `error` diagnostican cada búsqueda. |

**Siguiente paso y errores.** Pase el `pipeline_input.csv` de la comparación al tutorial 11 y conserve su tabla de relaciones. Una incompatibilidad de huellas exige un índice coherente con la configuración. Si falta un índice, confirme la ubicación y su integridad. Una fila con `historical_catalog_listing` acredita un registro de la instantánea, y para conocer stock contacte al proveedor por `catalog_id`.

## 11. Evaluar los análogos encontrados

**Qué hace y cuándo usarlo.** Somete el pool comercial al mismo screening que la entrada original. Use esta ruta si el pool ya se creó fuera del modo comercial integrado.

**Entrada y configuración completas.** El CSV generado en el tutorial 10 tiene este formato. La fila ilustrativa muestra el contrato de entrada y no identifica un producto real.

```csv
SMILES,molecule_id
CC(C)Cc1ccc(C(C)C(=O)O)cc1,CAS-0000001
```

Use la salida real de `compare` para preservar la relación con el catálogo. Use el mismo `tools.yaml`, JSON SVR, receptor y filtros del experimento que quiere reproducir. Si la búsqueda ya existe en otra carpeta, cambie `input_csv` por su ruta absoluta.

```bash
cat > "$U/rescreen.yaml" <<'YAML'
run_id: dyrk1a_rescreen
start_from: evaluate
input_csv: ${OUT}/enamine_search/pipeline_input.csv
receptor_pdbqt: ${REC}
receptor_pdb: null
vina_config: ${DYRK1A_VINA_CONFIG}
pocket:
  center: [7.80, 17.01, -47.09]
  size: [20, 20, 20]
evaluation:
  run_boltz: true
  boltz_environment: boltz2
  boltz_msa_mode: empty
  boltz_max_molecules: null
YAML
pipeline --config "$U/rescreen.yaml" --preflight
pipeline --config "$U/rescreen.yaml"
```

`input_csv` identifica el pool que reemplaza a las moléculas originales. `run_id` identifica un nuevo run. `start_from: evaluate` trata a los análogos como el conjunto de entrada y por eso la salida se llama `final_original_candidates.csv`. `receptor_pdbqt` y `receptor_pdb` fijan las estructuras. `center` y `size` el bolsillo. `vina_config` el perfil. `run_boltz`, `boltz_environment`, `boltz_msa_mode` y `boltz_max_molecules` controlan la política Boltz. Se mantienen los filtros del perfil nativo salvo override explícito.

**Resultados, continuación y errores.** Abra `$OUT/dyrk1a_rescreen/final/final_original_candidates.csv` y lea las columnas del tutorial 8. Para recuperar `catalog_id`, cruce su `molecule_id` con `candidate_id` de `fingerprint_comparison.csv` de esa misma búsqueda. El run aislado no genera la unión de linaje. Si no quedan moléculas tras filtros o ranking, revise `01_filtering/` y `02_original_evaluation/output/`. Si aparece un CAS que no cruza, verifique que ambos archivos provienen de la misma comparación.

## 12. Obtener la shortlist final para compra

**Qué hace y cuándo usarlo.** Recupera los análogos de moléculas aprobadas, los reevalúa y relaciona los candidatos finales con sus consultas e IDs de catálogo. Use esta ruta si dispone de un experimento de origen que produjo `final/candidates_for_chemist.csv` y `experiment.yaml`.

**Entradas y aprobación.** Use `$OUT/dyrk1a_evaluate` del tutorial 8 o un run equivalente. Copie el CSV del químico y marque `approved=true` para las filas aceptadas. También puede usar un CSV mínimo como el siguiente, sustituyendo el ID del ejemplo por uno presente en su fuente.

```csv
molecule_id,approved
DB01050,true
```

`true`, `yes`, `1` y `approved` se reconocen como afirmativos. Si omite esa columna, cada ID listado se interpreta como una aprobación explícita. Si añade SMILES, debe coincidir con el original. Mantenga las aprobaciones fuera del directorio de resultados del run de origen.

**YAML y comando.** Los ajustes científicos deben coincidir con el origen. Use el mismo JSON, configuración de evaluación, archivos de receptor y filtros y caja. Incluya `molecular_filters_config` si el origen lo usó.

```bash
export SOURCE_EXPERIMENT="$OUT/dyrk1a_evaluate"
export APPROVAL_CSV="$U/approved.csv"
cp "$SOURCE_EXPERIMENT/final/candidates_for_chemist.csv" "$APPROVAL_CSV"
```

Edite `approved.csv` y marque las filas que haya decidido aprobar. Guarde la configuración con el siguiente bloque.

```bash
cat > "$U/commercial.yaml" <<'YAML'
run_id: dyrk1a_purchase_shortlist
start_from: commercial
receptor_pdbqt: ${REC}
receptor_pdb: null
vina_config: ${DYRK1A_VINA_CONFIG}
pocket:
  center: [7.80, 17.01, -47.09]
  size: [20, 20, 20]
evaluation:
  run_boltz: true
  boltz_environment: boltz2
  boltz_msa_mode: empty
  boltz_max_molecules: null
commercial_search:
  source_experiment: ${SOURCE_EXPERIMENT}
  approval_csv: ${APPROVAL_CSV}
  providers: [enamine]
  mode: topk
  threshold: 0.5
  top_k: 20
  chunk_size: 100000
  cpus: 1
YAML
```

Ejecute el siguiente bloque después de guardar las aprobaciones.

```bash
pipeline --config "$U/commercial.yaml" --preflight
pipeline --config "$U/commercial.yaml"
```

`source_experiment` identifica el run previo y `approval_csv` sus aprobaciones. `providers` elige los catálogos registrados. `mode` es `topk` o `fixed`, `top_k` la cuota por huella, `threshold` el mínimo de `fixed`, `chunk_size` el bloque de huellas y `cpus` la asignación del comparador. `run_id` nombra el run comercial, `start_from` selecciona su ruta y el bloque de evaluación y receptor preserva los parámetros explicados en el tutorial 8.

**Resultados y decisión.** En `$OUT/dyrk1a_purchase_shortlist/final/`, `final_commercial_candidates.csv` contiene los campos de screening y ranking del tutorial 8. `final_commercial_lineage.csv` conserva las columnas de comparación del tutorial 10 y añade `original__*` para campos de la consulta aprobada y `commercial__*` para los de la molécula reevaluada. Una estructura puede tener varias relaciones comerciales.

Ordene por `final_rank`, revise similitudes, poses cuando proceda y el `catalog_id`. Solicite al proveedor disponibilidad, presentación, precio y plazo. Registre esa evidencia y la decisión de compra fuera del pipeline. No se generan pedidos. Un fallo de comparación científica indica que debe restaurar los mismos parámetros y archivos del origen. Ante una shortlist vacía, revise aprobaciones, coincidencias y filtros comerciales en `00_approved/`, `03_commercial_search/` y `04_commercial_filtering/`.

Si el pool ya está reevaluado por separado, puede preparar la misma revisión humana con el ranking del tutorial 11 y `fingerprint_comparison.csv` mediante el cruce CAS indicado allí. La decisión final y el pedido son manuales en ambas rutas.

## 13. Ejecutar una campaña completa de descubrimiento molecular

**Qué hace y cuándo usarlo.** Genera moléculas con uno o varios checkpoints PPO, evalúa y prioriza sus estructuras. Tras revisión humana, busca alternativas de catálogo y genera su shortlist reevaluada. Use esta campaña cuando su entrada inicial sea un modelo condicionado al bolsillo.

**Archivos y YAML completo.** Prepare `inference.yaml` del tutorial 1, `tools.yaml`, JSON de afinidad, receptor, pesos y archivos de condicionamiento. El CSV de metadatos tiene este formato completo. La recompensa es ilustrativa. Use la recompensa medida y rutas a pesos reales compatibles.

```csv
epoch,reward,checkpoint_path
1,0.42,/ruta/absoluta/dyrk1a_ppo_epoch_001.pt
2,0.58,/ruta/absoluta/dyrk1a_ppo_epoch_002.pt
```

```bash
export DYRK1A_REWARD_METADATA="/ruta/absoluta/checkpoint_rewards.csv"
cat > "$U/discovery.yaml" <<'YAML'
run_id: dyrk1a_discovery
start_from: generate
receptor_pdbqt: ${REC}
receptor_pdb: null
vina_config: ${DYRK1A_VINA_CONFIG}
pocket:
  center: [7.80, 17.01, -47.09]
  size: [20, 20, 20]
generation:
  inference_config: ${U}/inference.yaml
  pocket_str_path: ${WS}/PockLigGPT_official/conditioning/pocket_str_dyrk1a.txt
  pocket_emb_path: ${WS}/PockLigGPT_official/conditioning/pocket_dyrk1a.npy
  reward_metadata: ${DYRK1A_REWARD_METADATA}
  total_molecules: 100
  seed: 42
  device: auto
  strict_checkpoint_integrity: false
  stop_after: chemist_review
  checkpoint_selection:
    strategy: best_per_window
    num_checkpoints: 5
  allocation:
    strategy: reward_weighted
    reward_exponent: 2.0
evaluation:
  run_boltz: true
  boltz_environment: boltz2
  boltz_msa_mode: empty
  boltz_max_molecules: null
YAML
pipeline --config "$U/discovery.yaml" --preflight
pipeline --config "$U/discovery.yaml"
```

`inference_config`, `pocket_str_path` y `pocket_emb_path` vinculan el modelo con el bolsillo. `reward_metadata` selecciona pesos con su recompensa. `checkpoint_dir` es opcional. Las rutas relativas de checkpoints se resuelven desde ese directorio o desde el CSV. `total_molecules` es el presupuesto antes de deduplicar y debe permitir al menos una muestra por checkpoint. `seed` es la base a la que el script suma la época. `device` fija el dispositivo. `strict_checkpoint_integrity` añade SHA-256 de los pesos. `stop_after: chemist_review` ejecuta screening. `generation` termina antes. `strategy` en `checkpoint_selection` elige `best_per_window`, `best_only` o `explicit_epochs` con una lista `explicit_epochs`. `num_checkpoints` es el objetivo de ventanas. En `allocation`, `reward_weighted` requiere recompensas positivas y `reward_exponent` controla su peso. `uniform` reparte por igual. Los campos de receptor y evaluación son los del tutorial 8.

**Resultados.** En `$OUT/dyrk1a_discovery/00_generation/` encontrará:

| Archivo | Columnas |
| --- | --- |
| `checkpoint_selection.csv` | `checkpoint_epoch` y `checkpoint_reward` documentan selección. `checkpoint_path`, `checkpoint_file_size`, `checkpoint_modification_time_ns`, `checkpoint_sha256` e `integrity_mode` identifican los pesos. `weight`, `allocation` y `generation_seed` documentan el reparto y muestreo. |
| `generated_raw.csv` | `generated_smiles` es el candidato original. `checkpoint_epoch`, `checkpoint_reward`, `checkpoint_path` y `generation_seed` identifican su origen. `sample_index` es su índice dentro del checkpoint. |
| `generated_unique.csv` | `molecule_id` identifica la estructura deduplicada. `SMILES` y `canonical_smiles` contienen su representación canónica. |
| `generation_lineage.csv` | `molecule_id` y `canonical_smiles` enlazan las estructuras únicas con `generated_smiles` y los campos de origen e índice del CSV crudo. |
| `raw_by_checkpoint/epoch_*.csv` | `SMILES` de la inferencia individual. |

El run entrega `final/candidates_for_chemist.csv`, con el esquema del tutorial 8. Para continuar, copie sólo el bloque que crea `commercial.yaml` en el tutorial 12, exporte el nuevo origen y use otra ruta de aprobaciones. Guarde la decisión humana antes de lanzar el segundo tramo.

```bash
export SOURCE_EXPERIMENT="$OUT/dyrk1a_discovery"
export APPROVAL_CSV="$U/discovery_approved.csv"
cp "$SOURCE_EXPERIMENT/final/candidates_for_chemist.csv" "$APPROVAL_CSV"
```

Edite `discovery_approved.csv` con las aprobaciones reales. Después ejecute el siguiente bloque.

```bash
sed 's/^run_id: .*/run_id: dyrk1a_discovery_commercial/' \
  "$U/commercial.yaml" > "$U/discovery_commercial.yaml"
pipeline --config "$U/discovery_commercial.yaml" --preflight
pipeline --config "$U/discovery_commercial.yaml"
```

El resultado es la shortlist y el linaje descritos en el tutorial 12. Un CSV de recompensas sin archivos asociados bloquea generación: compruebe metadatos y rutas antes de repetir. Un YAML con `start_from: generate` termina en el límite de revisión aunque se declare una búsqueda comercial. Use el segundo YAML para continuar.

## 14. Ejecutar una campaña de drug repurposing

**Qué hace y cuándo usarlo.** Aplica el screening de 6EIF a una biblioteca de moléculas conocidas. Use IDs de DrugBank u otra base para conservar la identidad. El alcance de la campaña lo define el CSV.

**Entrada completa y YAML.** Este ejemplo pequeño preserva `drugbank_id` como metadato. Puede sustituir el CSV por su biblioteca completa. Si la exportación original trae `smiles` en minúsculas, renombre esa columna a `SMILES` y asegure un `molecule_id` único por registro.

```bash
cat > "$U/repurposing_input.csv" <<'CSV'
molecule_id,drugbank_id,SMILES
DB01050,DB01050,CC(C)Cc1ccc(C(C)C(=O)O)cc1
DB00571,DB00571,CC(C)NCC(O)COc1cccc2ccccc12
DB00564,DB00564,NC(=O)N1c2ccccc2C=Cc2ccccc21
CSV

cat > "$U/repurposing.yaml" <<'YAML'
run_id: dyrk1a_drug_repurposing
start_from: evaluate
input_csv: ${U}/repurposing_input.csv
receptor_pdbqt: ${REC}
receptor_pdb: null
vina_config: ${DYRK1A_VINA_CONFIG}
pocket:
  center: [7.80, 17.01, -47.09]
  size: [20, 20, 20]
evaluation:
  run_boltz: true
  boltz_environment: boltz2
  boltz_msa_mode: empty
  boltz_max_molecules: null
YAML
pipeline --config "$U/repurposing.yaml" --preflight
pipeline --config "$U/repurposing.yaml"
```

`run_id` diferencia la campaña, `start_from` elige screening directo y `input_csv` fija el universo de búsqueda. `receptor_pdbqt`, `receptor_pdb`, `pocket.center` y `pocket.size` seleccionan la estructura y caja. `vina_config`, `run_boltz`, `boltz_environment`, `boltz_msa_mode` y `boltz_max_molecules` controlan las mismas etapas del tutorial 8.

**Resultados, continuación y errores.** En `$OUT/dyrk1a_drug_repurposing/` las tablas usan las columnas de screening y ranking del tutorial 8, con `drugbank_id` como referencia de la biblioteca. Use `final/candidates_for_chemist.csv` para revisar identidad, ranking y predicciones. Si quiere continuar hacia alternativas comerciales, úselo como origen del tutorial 12. Si preflight rechaza IDs repetidos, corrija el CSV manteniendo el identificador de origen en `drugbank_id`. Si una biblioteca grande produce muchos rechazos, inspeccione el resumen de filtros antes de alterar el protocolo.

## 15. Buscar alternativas comerciales de una molécula conocida

**Qué hace y cuándo usarlo.** Parte de un SMILES conocido, busca análogos de catálogo y ofrece reevaluarlos contra 6EIF. Es útil cuando ya dispone de una estructura de referencia. La consulta puede ser una molécula que todavía no haya pasado el screening. Al interpretar la comparación considere por separado la similitud y la predicción de afinidad.

**Archivos, comando y YAML.** Este CSV de una fila es completo. Use el índice de Enamine, la infraestructura y el JSON externo de afinidad. La CLI de búsqueda se configura con flags y la reevaluación recibe YAML.

```bash
cat > "$U/known_compound.csv" <<'CSV'
molecule_id,SMILES
REFERENCE,CC(C)Cc1ccc(C(C)C(=O)O)cc1
CSV
(cd "$WS/CommercialAnalogSearch" && conda run -n commercial_search commercial-search compare \
  --input "$U/known_compound.csv" --index-root "$COMMERCIAL_INDEX_ROOT" \
  --providers enamine --mode topk --top-k 2 --cpus 1 --chunk-size 100000 \
  --output "$OUT/known_analogues")

cat > "$U/known_rescreen.yaml" <<'YAML'
run_id: dyrk1a_known_rescreen
start_from: evaluate
input_csv: ${OUT}/known_analogues/pipeline_input.csv
receptor_pdbqt: ${REC}
receptor_pdb: null
vina_config: ${DYRK1A_VINA_CONFIG}
pocket:
  center: [7.80, 17.01, -47.09]
  size: [20, 20, 20]
evaluation:
  run_boltz: true
  boltz_environment: boltz2
  boltz_msa_mode: empty
  boltz_max_molecules: null
YAML
pipeline --config "$U/known_rescreen.yaml" --preflight
pipeline --config "$U/known_rescreen.yaml"
```

En búsqueda, `--top-k 2` acota vecinos por huella y `--chunk-size` y `--cpus` controlan recursos. Puede pasar `--mode fixed --threshold 0.5` para recuperar a partir de un umbral de similitud. El YAML selecciona el pool, receptor, caja y protocolo descritos en el tutorial 8.

**Resultados, continuación y errores.** `$OUT/known_analogues/fingerprint_comparison.csv` contiene las similitudes y referencias comerciales descritas en el tutorial 10. `$OUT/dyrk1a_known_rescreen/final/final_original_candidates.csv` contiene el ranking descrito en el tutorial 8. Cruce `molecule_id` con `candidate_id` y compruebe el catálogo vigente por `catalog_id`. Si desea que la revisión de la referencia quede registrada, evalúe primero `known_compound.csv` como en el tutorial 8 y use el modo comercial del 12 con su aprobación. Un resultado sin análogos puede deberse al índice usado o al umbral de `fixed`. Compruebe el log y el catálogo antes de bajar el corte.

## 16. Adaptar el flujo a una proteína nueva

**Qué hace y cuándo usarlo.** Separa el cambio de diana de la configuración de ligandos, evaluación y recursos. Use un run y archivos nuevos para mantener trazabilidad. El ejemplo deja el nombre de la proteína y sus coordenadas como valores que debe medir en la estructura preparada.

| Activo o parámetro | Qué preparar o cambiar |
| --- | --- |
| `receptor_pdbqt` y `receptor_pdb` | Prepare la estructura de la diana con cadena, conformación y protonación adecuadas. Mantenga PDB y PDBQT en el mismo sistema de coordenadas. El PDB aporta la estructura original cuando se necesita. Boltz puede reconstruir a partir del PDBQT preparado. |
| `pocket.center` y `pocket.size` | Identifique el sitio de unión en esa misma estructura. Mida el centro en Å y elija una caja de docking que cubra el sitio sin reutilizar las coordenadas de 6EIF por defecto. |
| Boltz `protein.sequence`, `id`, `contacts` | Use la secuencia extraída de la cadena preparada, incluso si difiere de la secuencia de referencia completa. Reconstruya contactos con el centro y radio documentados. Verifique que los índices son posiciones de la secuencia y que `binder` coincide con el ID del ligando. |
| `boltz_msa_mode` y `boltz_msa_path` | Prepare un A3M para esa secuencia si usa `local`. `auto` puede generar un alineamiento nuevo y `empty` usa una secuencia. |
| PockLigGPT `pocket_str_path` y `pocket_emb_path` | Prepare la secuencia del nuevo bolsillo y su embedding por residuo con la representación, orden y dimensiones del entrenamiento. `pocket_emb_aa_start` debe alinear esos residuos con el prompt. La secuencia Boltz de cadena completa tiene otro propósito. |
| Checkpoint base, PPO, tokenizer y semillas | Conserve el modelo base y el tokenizer si siguen siendo compatibles con la arquitectura de condicionamiento. Use PPO entrenado o validado para la nueva diana. No trate pesos PPO de DYRK1A como adaptados automáticamente. Actualice `reward_metadata` y su directorio. Si debe entrenar, use el modo `train` con un perfil PPO, receptor y centro de recompensa específicos. |
| MolecularFilters, Tox21, ADMET-AI | Son modelos de molécula sin entrada de receptor y pueden reutilizarse. Si el estudio define otro protocolo, versionelo por separado. |
| SVR y Boltz-2 | Compruebe el dominio de aplicación del modelo SVR. Actualice el PDB si se usa como entrada. Los pesos generales Boltz-2 se reutilizan con nuevas secuencias, ligandos y plantilla. |
| Índices y aprobaciones | Los índices de catálogo se reutilizan. Cree un nuevo expediente de aprobaciones vinculado a la nueva evaluación. |

**Ejemplo de entrada y regeneración.** Use el CSV completo de preparación o su propia biblioteca. Exporte la ruta PDBQT, cadena y coordenadas medidas. Para reproducir la comprobación con 6EIF puede usar `"$REC"`, cadena `A` y `7.8,17.01,-47.09`. Este comando llama al constructor existente y escribe el YAML completo de Boltz y su mapa de residuos.

```bash
export NEW_REC="/ruta/absoluta/nueva_proteina_prepared.pdbqt"
export NEW_CHAIN="A"
export NEW_CENTER="X,Y,Z"
(cd "$WS/drug-repurposing" && PYTHONPATH="$WS/drug-repurposing/src" \
  conda run --no-capture-output -n repurposing_full python - \
  "$NEW_REC" "$U/new_target_boltz.yaml" "$NEW_CHAIN" "$NEW_CENTER" <<'PY'
import sys
from pathlib import Path
from repurposing_pipeline.wrappers.affinity_template_wrapper import build_affinity_template_from_pdb

receptor, output = map(Path, sys.argv[1:3])
chain = sys.argv[3]
center = tuple(float(value) for value in sys.argv[4].split(","))
if len(center) != 3:
    raise ValueError("El centro debe contener tres coordenadas")
build_affinity_template_from_pdb(receptor, output, center, radius=8.0, chain_id=chain)
PY
)
(cd "$WS/drug-repurposing" && conda run -n molecular_filters python run_boltz_only.py \
  --input-csv "$U/molecules.csv" --template "$U/new_target_boltz.yaml" \
  --receptor-pdbqt "$NEW_REC" --pocket-center="$NEW_CENTER" --pocket-radius 8 \
  --msa-mode empty --msa-cache-dir "$U/boltz_msa_cache" --runs-root "$OUT" \
  --run-id new_target_boltz --validate-only)
```

**YAML completo de screening para la nueva diana.** El siguiente bloque escribe el YAML con las coordenadas medidas. Cambie las tres dimensiones de `NEW_SIZE` si la caja de su diana requiere otras. Este YAML usa la plantilla generada automáticamente por el protocolo. `new_target_boltz.yaml` se usa al lanzar Boltz aislado.

```bash
export NEW_SIZE="20,20,20"
cat > "$U/new_target_evaluate.yaml" <<YAML
run_id: new_target_evaluate
start_from: evaluate
input_csv: "${U}/molecules.csv"
receptor_pdbqt: "${NEW_REC}"
receptor_pdb: null
vina_config: "${DYRK1A_VINA_CONFIG}"
pocket:
  center: [${NEW_CENTER}]
  size: [${NEW_SIZE}]
evaluation:
  run_boltz: true
  boltz_environment: boltz2
  boltz_msa_mode: empty
  boltz_max_molecules: null
YAML
pipeline --config "$U/new_target_evaluate.yaml" --dry-run
pipeline --config "$U/new_target_evaluate.yaml" --preflight
pipeline --config "$U/new_target_evaluate.yaml"
```

El perfil JSON de ejemplo puede reutilizarse si los modelos y recursos corresponden al nuevo estudio. Si necesita otro receptor original o un JSON adaptado, edite `receptor_pdb` y `vina_config` del ejemplo. Para generación, copie el YAML de inferencia del tutorial 1, actualice condicionamiento, pesos y semillas, y use esas rutas en el bloque `generation` del tutorial 13. El screening integrado reconstruye la plantilla usando la cadena `A`. Para un bolsillo de otra cadena, prepare una estructura científicamente equivalente que identifique la cadena de interés como `A` o use el lanzador Boltz aislado con una plantilla validada para esa cadena.

**Salidas y errores.** La validación imprime longitud de la secuencia, contactos y correspondencias con el receptor. El mapa `new_target_boltz.residue_mapping.json` documenta cadena, residuos y posiciones. El screening escribe los CSV del tutorial 8 bajo `$OUT/new_target_evaluate/`. Si no se encuentran contactos, confirme cadena, coordenadas y radio en el mismo sistema del PDBQT. Si Boltz rechaza la secuencia, compare la firma de cadena del mapa con el receptor. Si falla PockLigGPT con el embedding nuevo, compruebe número y orden de residuos, dimensiones y tokenizer antes de ejecutar la campaña.
