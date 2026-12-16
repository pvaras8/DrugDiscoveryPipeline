# Plan de limpieza de DrugDiscoveryPipeline V2

**Estado: auditoría y propuesta para aprobación.** La revisión cubrió 79 rutas versionadas, los cambios presentes en el árbol de trabajo, los archivos ignorados visibles y las dependencias externas declaradas. El repositorio local contiene resultados de 5AAN. El árbol de LOVELACE no está montado en esta máquina, por lo que su inventario efectivo queda pendiente de una inspección autorizada en el clúster.

## Inventario y decisión propuesta

KEEP conserva el archivo en su ubicación. MOVE lo reubica con actualización de referencias. ARCHIVE lo conserva en la sección de compatibilidad. DELETE propone retirar únicamente un residuo revisado. REVIEW requiere evidencia adicional antes de decidir.

| Clasificación | Archivos o grupo | Motivo y condición |
|---|---|---|
| KEEP | `run_pipeline.py`, `pipeline/`, `adapters/` | Entradas CLI, loaders, adaptadores, validación, bloqueo, recuperación, ejecución y linaje. `pipeline/config.py` sigue atendiendo legacy y aporta utilidades compartidas. |
| KEEP | `tests/`, incluidos `test_pipeline_v1.py`, `test_pipeline_v2.py`, `test_run_lock.py` y `test_hpc_recovery.py` | Cobertura activa de compatibilidad, ejecución, concurrencia y recuperación. Los archivos que producen las pruebas son temporales. |
| KEEP | Los 15 YAML de `configs/experiments/` | Los 14 ejemplos de la publicación inicial y el ejemplo 5AAN de generación. Preservar todos los puntos de entrada y escenarios. |
| KEEP | `configs/protocols/{reference,5aan}.yaml`, `configs/targets/{dyrk1a,5aan,new_target.example}.yaml`, `configs/infrastructure/local.yaml` | Perfiles de V2 y plantilla de diana. La infraestructura de ejemplo da una base versionada y portable entre checkouts hermanos. |
| MOVE | `configs/examples/dyrk1a_inference.yaml`, `03_filters_tox21.yaml`, `docking_only.vina.json`, `boltz_only_6eif.yaml` | Pasar a `configs/native/{pockliggpt,molecular_filters,vina,boltz}/`. Son entradas nativas de V2 y también aparecen en tutoriales. Actualizar sus consumidores en la misma revisión. |
| MOVE, condicionado | `configs/examples/models` | Enlace relativo al directorio de modelos de MolecularFilters. Mantenerlo junto al YAML de filtros con el destino relativo recalculado y comprobar la resolución de ambos modelos. Los modelos permanecen en MolecularFilters. |
| KEEP | `configs/examples/{dyrk1a_smoke.csv,05_search_api.yaml,README.md}` | Fixture de pruebas y de varios experimentos, ejemplo del API de una huella y catálogo de ejemplos. El CSV conserva su excepción explícita en Git. |
| ARCHIVE | `configs/examples/{02_generation,02_04_generate_to_review,03_04_repurposing,05_08_commercial_approved,07_commercial_rescreen,tools}.yaml` | Agrupar bajo `configs/legacy/examples/`. Preservar contenido científico, referencias y comandos usados en documentación. Validar carga por la ruta histórica mediante alias antes de cambiarla. |
| KEEP | `configs/evaluate_csv.example.yaml` y `configs/legacy/evaluate_csv.example.yaml` | Ya forman un alias histórico con archivo archivado. Conservar como patrón de compatibilidad y comparar la configuración efectiva. |
| ARCHIVE, condicionado | `configs/{commercial_approved.example,generate_to_chemist.example,train_to_chemist.example,example_experiment,tools_hpc,tools_local.example}.yaml` | Trasladar al archivo legacy sólo con alias que conserven los comandos existentes. Los dos perfiles de infraestructura siguen siendo dependencias de comandos anteriores. Entrenamiento PPO, seguimiento desde runs antiguos y el modo legacy sin pausa no tienen sustitución completa. |
| KEEP | `README.md`, `docs/`, `environment.yml`, `pyproject.toml`, `.gitignore` | Conservar guías de usuario y compatibilidad, metadatos de instalación y política de Git. Actualizar el mapa de rutas tras la aprobación. |
| REVIEW | `configs/experiments/5aan_generate.yaml`, `configs/targets/5aan.yaml` y `configs/infrastructure/lovelace.local.yaml` | Hay cambios de trabajo y referencias a activos del clúster. Verificar qué valores pertenecen a campañas activas y qué ejemplos deben ser portables. Conservar la copia local. |
| REVIEW | `configs/5aan_commercial.local.yaml` y `configs/5aan_full_v2.local.yaml` | Configuraciones ignoradas con posible relación con runs históricos. Confirmar propietario, procedencia y consumidores antes de decidir. |
| KEEP | `input_csvs/`, `receptors/`, `runs/` y sus `.gitkeep` | Conservar entradas, estructuras, resultados y trazabilidad. Los CSV locales de ranking, evaluación Boltz y revisión química tienen contenido científico. |
| REVIEW | `runs/5aan/` y `runs/5aan_nicola/` | Contienen resultados de docking, SVR, Boltz o Enamine y linaje. Tratarlos como científicos hasta que su propietario clasifique cada run. |
| REVIEW | Directorio raíz `examples/` | Está vacío y Git no lo versiona. Revisar si lo usa algún flujo externo antes de retirar el directorio local. |
| REVIEW | `.pytest_cache/` y `__pycache__/` de raíz, adaptadores, pipeline y tests | Cachés ignoradas y regenerables en principio. Excluirlas del lote de eliminación hasta inventariar sus archivos individualmente. |
| DELETE, previa aprobación | `.DS_Store` en la raíz | Metadatos de Finder en el directorio del repositorio. La CLI y sus loaders no los consumen. |
| DELETE, previa aprobación | `configs/.DS_Store` | Metadatos de Finder en la carpeta de perfiles. Los loaders y el descubrimiento de ejemplos seleccionan YAML por ruta. |
| REVIEW | `runs/.DS_Store`, `runs/5aan/.DS_Store` | Metadatos de Finder dentro del árbol protegido de runs. Dejar fuera del lote del repositorio. |

Git no tiene scripts de shell o Slurm versionados en este checkout. Los scripts Python ejecutables identificados pertenecen al orquestador, adaptadores o pruebas. No se propone retirar ninguno.

## Mapa de dependencias

### Entradas V2 y perfiles

Todos los experimentos encadenan `run_pipeline.py → pipeline/config_v2.py → pipeline/workflow_v2.py → adapters/`. Los ejemplos inspeccionados apuntan a `configs/infrastructure/lovelace.local.yaml`, que existe localmente y está ignorado. Un checkout limpio necesita que se aprovisione ese perfil o que los ejemplos portables apunten a `configs/infrastructure/local.yaml`. Este cambio se propone únicamente para las copias de ejemplo, tras distinguirlas de los YAML usados por runs existentes.

| Experimentos | Perfiles y recursos directos |
|---|---|
| `physchem.yaml`, `tox21.yaml` | Protocolo `reference` → YAML de filtros → modelos nativos de MolecularFilters. Fixture `dyrk1a_smoke.csv`. |
| `admet_ai.yaml` | Protocolo `reference`, fixture y `admet_ai_custom/predict_csv.py` con sus recursos empaquetados. |
| `dyrk1a_generate.yaml`, `dyrk1a_discovery.yaml` | Protocolo `reference` → inferencia nativa. Diana DYRK1A → secuencia, embedding, checkpoint base y CSV de recompensas que referencia checkpoints PPO. Discovery añade screening, aprobación y seguimiento comercial. |
| `5aan_generate.yaml` | Diana 5AAN y protocolo `5aan` → inferencia, condicionamiento y checkpoints del checkout PockLigGPT. El perfil de diana declara además una plantilla Boltz que la etapa de generación no consume. |
| `dyrk1a_docking.yaml`, `dyrk1a_boltz2.yaml` | Diana DYRK1A y fixture. Docking consume el JSON aislado y PDBQT. Boltz directo consume la plantilla 6EIF declarada o puede construirla según la configuración de diana. |
| `dyrk1a_screening.yaml`, `dyrk1a_repurposing.yaml` | Diana, filtros, JSON nativo Vina/SVR y política Boltz del protocolo. El primero usa el fixture y el segundo requiere `input_csvs/drugbank_SMILES.csv`. |
| `dyrk1a_svr.yaml`, `dyrk1a_ranking.yaml` | CSV importados `runs/imported/vina_results.csv` y `runs/imported/final_results.csv`, respectivamente. SVR necesita además los PDBQT referidos por el CSV y el predictor externo. Ranking llama a la API nativa. |
| `enamine_analogues.yaml` | Fixture, CLI `commercial-search compare` e índices Morgan y RDKit Path. Entrega `fingerprint_comparison.csv` y `pipeline_input.csv`. |
| `dyrk1a_rescreen.yaml` | Screening sobre `runs/imported/pipeline_input.csv`, con diana y protocolo de reevaluación. |
| `dyrk1a_approved_followup.yaml` | Run de origen, candidatos para el químico, CSV de aprobación, índices comerciales y protocolo compatible con el origen. Actualmente el origen configurado apunta a `dyrk1a_screening` y el ejemplo de screening declara `dyrk1a_screening_msa`. Revisar el emparejamiento sólo en ejemplos portables. |

### Recursos nativos y consumidores indirectos

- **Inferencia PockLigGPT.** El YAML local declara parámetros de inferencia, tokenizer, semillas, checkpoint y condicionamiento. Las rutas internas las interpreta PockLigGPT desde su propio directorio de trabajo. V2 aporta los activos configurados en la diana. Cambiar la ubicación del YAML requiere actualizar el perfil y las guías que lo invocan. Los pesos, secuencias y embeddings permanecen en su repositorio o almacenamiento actual.
- **Filtros.** El perfil local declara modelos relativos y depende del enlace `models`. El orquestador combina el perfil con defaults nativos y genera una configuración efectiva. Verificar las rutas absolutas y huellas de los modelos antes y después del traslado.
- **Vina y SVR.** El JSON de docking aislado vive en `configs/examples/`. El screening usa el JSON de `drug-repurposing/config/vina.json` o su copia local configurada. El bloque de afinidad remite al script, entorno, modelo y metadatos del predictor externo. El doble uso de JSON corresponde a dos interfaces distintas.
- **Boltz.** La plantilla local 6EIF es entrada del lanzador directo y ejemplo documentado. El screening compuesto usa su constructor nativo. `boltz_msa_cache` es un recurso compartido que puede ser externo a `runs/`.
- **Legacy.** `configs/tools_hpc.yaml`, `tools_local.example.yaml` y `examples/tools.yaml` parecen similares, pero difieren en entornos, ejecutables, rutas y cobertura de PPO. Los ejemplos legacy documentan enfoques distintos. El candidato a consolidar primero es la ubicación de los archivos, con sus rutas originales preservadas por alias.

Los loaders de experimentos resuelven rutas relativas desde el YAML real, incluidos los destinos de enlaces. Los manifiestos de V2 y nativos registran rutas, identidad, huellas y salidas. Reorganizar archivos puede afectar `--resume` aunque sus bytes sean iguales. Las referencias a ejemplos están principalmente en README, QUICK_REFERENCE, QUICKSTART, EXAMPLES, CONFIG_REFERENCE, PIPELINE_STAGES, USER_GUIDE, LEGACY_EXECUTION, YAML_EXECUTION_PROPOSAL y WORKSPACE_RELEASE. La prueba V2 también usa la ruta fija del fixture.

## Estructura final propuesta

```text
configs/
  experiments/       # 15 experimentos V2
  infrastructure/    # Plantilla versionada y perfiles locales ignorados
  protocols/         # Políticas de orquestación
  targets/           # Diana y referencias a activos científicos
  native/
    pockliggpt/
    molecular_filters/
    vina/
    boltz/
  examples/          # Fixture, ejemplo del API comercial e índice de ejemplos
  legacy/
    examples/        # Casos y perfiles de compatibilidad
adapters/
pipeline/
tests/
docs/
input_csvs/
receptors/
runs/
```

Durante la transición se mantienen aliases en rutas anteriores. Si un checkout no materializa enlaces simbólicos, se documenta la ruta archivada explícita. Los archivos locales para runs que puedan reanudarse conservan las rutas originales con las que fueron generados.

### Revisión de `.gitignore`

Las reglas actuales cubren `runs/`, salidas, modelos, bases de datos, índices, `.DS_Store`, bytecode, caché de pytest y los sufijos `.local.yaml`, `.local.yml` y `.local.json`. Mantener las excepciones de los `.gitkeep` y del fixture.

Tras aprobación, añadir patrones acotados para `/.ruff_cache/`, `/.mypy_cache/`, `/.coverage`, `/htmlcov/` y logs de scheduler como `slurm-*.out`. Para scratch genérico usar un directorio dedicado e ignorado, en vez de ignorar todos los `*.out`, `*.err`, `*.tmp` o archivos de trabajo Slurm, que podrían corresponder a datos o scripts que sí deban revisarse. Consolidar las reglas de checkpoints y caché que se solapan tras comprobar los patrones efectivos con `git check-ignore`. Una regla de Git no autoriza eliminar el archivo físico.

## Plan independiente para runs en LOVELACE

**Fase A, inventario de sólo lectura.** Registrar por run su ruta real, propietario, tamaño, fechas, identificador del trabajo, estado en el scheduler, manifiesto, diana, perfil efectivo, código utilizado, referencias a checkpoints y consumidores. Incluir dependencias hacia otros runs mediante `source_experiment`, aprobaciones, pools importados, comparaciones comerciales, rutas de poses y referencias desde notebooks o scripts de lote. El nombre `test`, `smoke` o la fecha son indicios, no evidencia suficiente de que un run sea descartable. Ejemplo de inventario cuando el operador esté en Mirmidon:

```bash
cd /LUSTRE/users/pvaras/DrugDiscoveryPipeline
find runs -type f \( -name workflow.json -o -name manifest.json -o -name summary.json -o -name owner.json -o -name experiment.yaml \) -print
find runs -type d \( -name .workflow.lock.d -o -name .checkpoints -o -name attempts \) -print
du -h -d 2 runs
```

| Clase | Evidencia para clasificar | Acción propuesta |
|---|---|---|
| Activo o reanudable | Trabajo en cola o ejecución, procesos hijos, bloqueo con propietario vigente o intención de `--resume` | Excluir del lote. Un lock antiguo o una fecha de modificación antigua no prueban inactividad. |
| Científico | Entradas reales, resultados revisados, screening, docking, Boltz, SVR, linaje comercial, aprobación o checkpoints | Conservar el árbol completo, incluidos logs e intentos. Cualquier traslado requeriría su propio plan de preservación de referencias. |
| Técnico confirmado | Fixture o doble identificado, propósito de validación explícito, trabajo terminado y ausencia de consumidores | Proponer archivo reversible tras aprobación individual. Revisar antes el contenido, incluidos logs y outputs intermedios. |
| Desconocido o parcial | Evidencia insuficiente, manifiesto ausente, fallo o checkpoints presentes | REVIEW. Los intentos fallidos pueden servir para reanudar o reproducir una ejecución. |
| Caché compartida | MSA, copia de índice u otro almacenamiento reutilizado | Inventario separado. Los índices, modelos y checkpoints quedan fuera del plan de eliminación. |

**Fase B, aprobación y verificación.** Entregar una lista por ruta con su clase, tamaño, evidencia, dependencias y acción propuesta. Para un archivo reversible ya aprobado, registrar rutas e integridad antes de mover. Comprobar la referencia de origen y el estado del scheduler justo antes de actuar. Conservar el manifiesto de traslado y verificar que el destino contiene todos los archivos previstos. Los resultados experimentales quedan fuera de cualquier lote de eliminación.

## Riesgos y verificación después de la aprobación

| Riesgo | Control |
|---|---|
| Rutas relativas rotas por MOVE o ARCHIVE | Resolver las rutas antes y después, comprobar los dos enlaces y actualizar referencias en la misma intervención. |
| Cambiar inadvertidamente la identidad científica o de reanudación | Comparar configuración efectiva y huellas. Verificar el alias legacy con el loader real. Probar reanudación sobre fixtures, no sobre runs activos. |
| Ejemplos V2 sin perfil portátil | Probar los 15 desde un checkout sin `lovelace.local.yaml` y documentar activos externos. Ejecutar preflight selectivo donde esos activos estén disponibles. |
| Confundir resultados reales con pruebas por el nombre del run | Confirmar procedencia, consumidor, scheduler, bloqueos y propietario antes de decidir. |
| Incluir configuración privada o ignorar una entrada pública por error | Verificar `git status`, `git check-ignore -v`, patrones para fixtures y staging por ruta. |

Después de aprobar el alcance, aplicar primero los movimientos de configuraciones y la documentación, luego verificar con `python -m pytest -q`, ejecutar los 15 dry-run V2 y los dry-run legacy por ruta histórica y archivada, y comprobar enlaces y resolución de perfiles. Las propuestas DELETE se limitan a los dos archivos Finder revisados, cada uno sujeto a aprobación. El inventario y aprobación de LOVELACE se gestionan por separado.

## Resultado de la limpieza local aprobada

Esta sección registra lo aplicado. Las tablas anteriores conservan la auditoría previa y su justificación.

| Operación | Rutas |
|---|---|
| Movidos a `configs/native/` | `pockliggpt/dyrk1a_inference.yaml`, `molecular_filters/03_filters_tox21.yaml`, `molecular_filters/models` (enlace), `vina/docking_only.vina.json`, `boltz/boltz_only_6eif.yaml`. Los nombres de origen siguen disponibles mediante enlaces. |
| Archivados en `configs/legacy/` | `commercial_approved.example.yaml`, `example_experiment.yaml`, `generate_to_chemist.example.yaml`, `train_to_chemist.example.yaml`, `tools_hpc.yaml`, `tools_local.example.yaml`. La evaluación CSV ya estaba archivada. Pase por la ruta anterior o por la canónica. |
| Archivados en `configs/legacy/examples/` | `02_generation.yaml`, `02_04_generate_to_review.yaml`, `03_04_repurposing.yaml`, `05_08_commercial_approved.yaml`, `07_commercial_rescreen.yaml`, `tools.yaml`. |
| Eliminados | `.DS_Store` de la raíz y `configs/.DS_Store`. |
| Actualizados | Los 15 YAML V2 apuntan al perfil versionable `configs/infrastructure/local.yaml`. El origen del seguimiento coincide con `runs/unified/dyrk1a_screening_msa`. `reference.yaml` y la diana DYRK1A consultan las rutas nativas. Se actualizaron README, guía rápida, ejemplos, referencia de configuración, guía legacy, especificación V2 y catálogo de ejemplos. |
| Exclusiones locales | Se conservaron `configs/infrastructure/lovelace.local.yaml` y los dos YAML legacy privados. `configs/private/5aan_generate.local.yaml` guarda una copia de la configuración de generación previa al cambio de perfil, con la misma profundidad de ruta. `.gitignore` añade cachés de análisis y salida Slurm. |

Se comprobó la rama remota `main` en `df777f6c01c1e870700941ec4ba398365e89fd04`. Esa revisión contiene los 15 experimentos generales, el perfil base y sus perfiles de protocolo y diana. Esta reorganización está pendiente de revisión local.

Validación local de la limpieza: 72 pruebas aprobadas, 15 dry-runs V2 portables, uno del perfil local preservado y 22 invocaciones legacy entre rutas históricas, archivadas y locales. Las rutas equivalentes de los YAML archivados se compararon con los loaders reales y con variables de entorno de prueba. Un dry-run comprueba que el experimento se puede planificar. Los datos y artefactos científicos externos siguen siendo requisitos para preflight o ejecución.

### Inventario de sólo lectura en Mirmidon

```bash
cd /LUSTRE/users/pvaras/DrugDiscoveryPipeline
find runs -mindepth 1 -maxdepth 2 -type d -print
find runs -type f \( -name workflow.json -o -name manifest.json -o -name summary.json -o -name owner.json -o -name experiment.yaml \) -print
find runs -type d \( -name .workflow.lock.d -o -name .checkpoints -o -name attempts \) -print
du -h -d 2 runs
if command -v qstat >/dev/null 2>&1; then qstat -u "$(id -un)"; fi
if command -v squeue >/dev/null 2>&1; then squeue -u "$(id -un)"; fi
```

Antes de clasificar un run, cruce su manifiesto con el scheduler y con referencias a `source_experiment`, aprobaciones, poses, checkpoints y resultados importados. Los casos técnicos y científicos se registran por separado conforme a la tabla del plan.
