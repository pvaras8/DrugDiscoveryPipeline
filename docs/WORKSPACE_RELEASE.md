# Consolidación de DrugDiscoveryPipeline V2

V2 es el procedimiento recomendado. La [referencia rápida](QUICK_REFERENCE.md) cubre los 14 experimentos y la [guía de compatibilidad](LEGACY_EXECUTION.md) conserva la CLI anterior. La consolidación V2 conserva la compatibilidad con los experimentos anteriores. Esta página registra la auditoría y las revisiones complementarias.

## Auditoría de YAML anteriores

| YAML anterior | Equivalente V2 y comprobación | Decisión |
| --- | --- | --- |
| `configs/evaluate_csv.example.yaml` | `dyrk1a_screening.yaml` o `dyrk1a_repurposing.yaml` con `steps: [screening]` y los archivos originales. Para igualar el perfil antiguo seleccione el mismo receptor, caja y archivos nativos, y `overrides.boltz.msa_mode: auto`. La prueba de equivalencia con dobles comparó aceptados, resultados y candidatos para revisión. | Archivado en `configs/legacy/`. El enlace original conserva la invocación. Comparé la configuración efectiva antes y después y comprobé el dry-run por ambos caminos. |
| `configs/example_experiment.yaml` | Tiene screening y, en modo legacy, búsqueda comercial automática. V2 exige un origen con decisiones explícitas para el seguimiento comercial. También incluye un caso explícito de tolerancia a receptor poco protonado. | Se conserva. |
| `configs/generate_to_chemist.example.yaml` | `steps: [generate, screening]` cubre la ruta científica general. Cambian la configuración y las comprobaciones de activos. El ejemplo antiguo apunta a sus propios pesos, bolsillo y perfil. | Se conserva para ese recorrido previo. |
| `configs/commercial_approved.example.yaml` | `dyrk1a_approved_followup.yaml` desde un screening compatible. V2 materializa el protocolo y verifica la identidad científica del origen. Los directorios y artefactos de ejecuciones antiguas pueden no satisfacer esa comparación. | Se conserva. |
| `configs/train_to_chemist.example.yaml` | El paso `generate` de V2 consume checkpoints existentes. El entrenamiento PPO sigue disponible por la ruta anterior. | Se conserva. |
| `configs/tools_hpc.yaml` y `configs/tools_local.example.yaml` | `configs/infrastructure/local.yaml` es la base modular de V2. Los YAML sin versión siguen necesitando un `--tools-config` y el perfil HPC contiene la configuración de entrenamiento. | Se conservan. |
| `configs/examples/` | Conviven ejemplos nativos, experimentos anteriores y fixtures que V2 referencia directamente. | Se conserva la colección, incluidos el CSV de prueba y el enlace a los modelos nativos. |
| `configs/*.local.yaml` presentes en la copia de trabajo | Son configuraciones del investigador. La equivalencia de un flujo general no certifica que sus activos locales coincidan. | Se conservan fuera de staging. |

El enlace de compatibilidad en `configs/evaluate_csv.example.yaml` necesita un checkout con enlaces simbólicos habilitados. En instalaciones que materialicen un enlace como texto use directamente `configs/legacy/evaluate_csv.example.yaml`. Las rutas relativas del YAML archivado se ajustaron para seguir resolviendo los mismos archivos.

## Revisiones de referencia y entornos

Los SHA corresponden a los checkouts locales auditados. En los seis, `HEAD` coincidía con la referencia remota de seguimiento guardada localmente. La auditoría no actualizó esas referencias. Estos SHA identifican una base de compatibilidad de interfaces. La ejecución científica de punta a punta requiere los entornos y artefactos de la campaña.

| Repositorio y rama | SHA de referencia | Entorno y contrato |
| --- | --- | --- |
| DrugDiscoveryPipeline · `main` | `250f9b9c037c383117327e3503469c9a30f16668` + cambios V2 pendientes | Python 3.11 y PyYAML 6. El código V2 corresponde a la revisión que contiene este documento. |
| CommercialAnalogSearch · `main` | `52f9ec5ba530f33965b9d6b027eee7092c4f7618` | CLI `commercial-search compare`. Declara Python ≥3.11 y FPSim2 0.7.x. Se probó Python 3.14.6, FPSim2 0.7.4, RDKit 2026.9.2 y pandas 3.1.1 en su .venv local. |
| MolecularFilters · `main` | `ca074f12bee2f29d90434e339409fffcc507a7f9` | Se probó Python 3.11.18, RDKit 2024.09.6, Chemprop 2.1.0, PyTorch 2.5.1 y XGBoost 2.1.3. |
| drug-repurposing · `main` | `1a1f5fd6f0a927f6256de06a9d99b20fe0a368d0` | Boltz 2.1.0 en su manifiesto. CLI de docking, CLI Boltz directo y APIs de ranking y afinidad. Pruebas de orquestación en Python 3.11.18. El entorno de producción requiere Vina, Meeko y un entorno Boltz con dependencias CUDA. |
| PockLigGPT_official · `feature/affinity-scoring` | `dffc64943db7675ebd220305e71db62466fc026b` | `scripts/generate_multi_checkpoint.py`. El entorno nativo declara Python 3.10 y dependencias de entrenamiento e inferencia. Las pruebas parciales usaron Python 3.11.18. El YAML de inferencia modificado localmente se excluye de la propuesta. |
| admet_ai_custom · `main` | `17833c0dd060e7b9a0f6a0f45f277bcb3474d3b8` | `predict_csv.py`. El paquete declara Python ≥3.11, Chemprop ≥2.2.2 y Torch ≥2.8. Las pruebas de la interfaz CSV usaron dobles de modelo en Python 3.11.18. |

Mantenga los entornos separados por herramienta. Guarde la exportación de cada entorno fuera de los perfiles públicos y registre los SHA finalmente publicados. Para una campaña, archive también el protocolo efectivo y el manifiesto del run, versiones CUDA/Vina/Meeko, la identidad de modelos, checkpoints y tokenizador e integridad y versión de los dos índices de Enamine. Use rutas locales para estructuras, credenciales y artefactos externos.

## Validación de publicación

| Repositorio | Resultado |
| --- | --- |
| DrugDiscoveryPipeline | 60 pruebas aprobadas. 14 dry-run V2 y 6 invocaciones legacy, incluidas las dos rutas del YAML archivado. |
| CommercialAnalogSearch | 22 pruebas aprobadas en la .venv local. |
| MolecularFilters | 12 pruebas aprobadas. XGBoost emitió una advertencia de versión al cargar un artefacto existente. |
| drug-repurposing | 67 pruebas ligeras de interfaces y protocolo aprobadas. La suite completa se bloqueó al cargar módulos de Boltz y por dependencias ausentes como Triton y requests en el entorno de prueba. |
| PockLigGPT_official | 14 pruebas aprobadas y 2 bloqueadas en el subconjunto ejecutado por falta de un motor Parquet. La suite completa no pudo recopilar casos que importan SELFIES u OmegaConf. |
| admet_ai_custom | 4 pruebas de interfaz CSV aprobadas con dobles. |

La auditoría comprendió pruebas ligeras. Las campañas completas, pesos privados y ejecuciones con GPU siguen pendientes de validación en la infraestructura de producción.

## Propuesta de commits independientes

| Repositorio | Commit propuesto y contenido |
| --- | --- |
| DrugDiscoveryPipeline | `feat: consolidate schema v2 workflows and compatibility docs`. Incluir `run_pipeline.py`, los cambios y adaptadores nuevos en `adapters/` y `pipeline/`, `tests/test_pipeline_v2.py`, `README.md`, `docs/`, `.gitignore` y los perfiles versionables de `configs/examples/`, `experiments/`, `infrastructure/`, `protocols/`, `targets/` y `legacy/`. Incluir el cambio de tipo a enlace del archivo anterior. |
| CommercialAnalogSearch | `chore: ignore local commercial queries and index artifacts`. Sólo `.gitignore`. Los archivos locales de consulta y candidatos quedan fuera. |
| MolecularFilters | `chore: ignore local screening artifacts and credentials`. Sólo `.gitignore`. Los dos modelos nativos ya versionados se mantienen como excepciones explícitas. |
| drug-repurposing | `chore: ignore local Boltz artifacts and credentials`. Sólo `.gitignore`. |
| PockLigGPT_official | `chore: protect local inference overrides and model artifacts`. Sólo `.gitignore`. Mantener el cambio local de `config/inference/sequence_add.yaml` fuera del commit. |
| admet_ai_custom | `chore: ignore local ADMET artifacts and credentials`. Sólo `.gitignore`. |

Use staging por rutas y compruebe `git diff --cached --name-status` antes de confirmar. Los patrones de exclusión protegen archivos nuevos. Un archivo ya versionado puede aparecer en un commit aunque coincida con un patrón. La revisión de exclusiones mantuvo los fixtures públicos y activos de referencia que ya estaban versionados.

## Revisiones complementarias de la consolidación

Cada revisión añade sólo reglas de exclusión. Las revisiones de referencia de la tabla anterior conservan los mismos contratos de ejecución.

| Repositorio | Rama | SHA |
| --- | --- | --- |
| CommercialAnalogSearch | `main` | `b44758a201fad4cdf6382d089bb89294519de49f` |
| MolecularFilters | `main` | `ef6cbef65dae522cfc24b3a965a507f32a18e19f` |
| drug-repurposing | `main` | `dbf1421ea9275dcb0715d1d7dbf2bf2153688747` |
| PockLigGPT_official | `feature/affinity-scoring` | `fe6a35bc1aa7c936615c0b600a53078895ea032b` |
| admet_ai_custom | `main` | `65b7352fec37baf93e3ef19e7817a603c3f62ceb` |
