# DrugDiscoveryPipeline

DrugDiscoveryPipeline coordina generación molecular, filtros, docking, SVR, Boltz-2, ranking y búsqueda comercial mediante las interfaces nativas de los repositorios del workspace.

## Empezar con V2

1. Configure los repositorios, entornos y recursos en [configs/infrastructure/local.yaml](configs/infrastructure/local.yaml).
2. Elija uno de los 15 archivos de [configs/experiments/](configs/experiments/) y cambie sus entradas, ID y diana. Los perfiles de proteína se guardan en [configs/targets/](configs/targets/) y los protocolos reproducibles en [configs/protocols/](configs/protocols/).
3. Desde la raíz del repositorio, use el entorno del orquestador y ejecute el YAML.

```bash
conda env create -f environment.yml
conda activate drug_discovery_pipeline
python run_pipeline.py --config configs/experiments/dyrk1a_screening.yaml --dry-run
python run_pipeline.py --config configs/experiments/dyrk1a_screening.yaml --preflight
python run_pipeline.py --config configs/experiments/dyrk1a_screening.yaml
```

El `--dry-run` muestra los comandos. El `--preflight` comprueba los requisitos de las etapas seleccionadas. La ejecución deja los resultados y su manifiesto en `runs/unified/<run_id>/` con los perfiles distribuidos. Una campaña completa se detiene para revisar candidatos y se retoma con el mismo YAML y `--resume`.

- [Referencia rápida](docs/QUICK_REFERENCE.md)
- [Contrato de la configuración V2](docs/YAML_EXECUTION_PROPOSAL.md)
- [Interfaces y dependencias](docs/MODULE_INTERFACES.md)
- [Compatibilidad con YAML anteriores](docs/LEGACY_EXECUTION.md)
- [Auditoría de consolidación y propuesta de commits](docs/WORKSPACE_RELEASE.md)

Los perfiles nativos viven en [configs/native/](configs/native/) y los YAML anteriores en [configs/legacy/](configs/legacy/), con enlaces desde sus rutas históricas. Los experimentos antiguos siguen usando `--config` y `--tools-config`. La revisión de disponibilidad y la compra se realizan con el proveedor fuera del pipeline.
