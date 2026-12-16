> Para experimentos nuevos use [la guía rápida V2](QUICK_REFERENCE.md). Esta página conserva el recorrido anterior.

# Primeros pasos con DrugDiscoveryPipeline

Coloque los seis repositorios como directorios hermanos y ejecute los comandos desde la raíz de `DrugDiscoveryPipeline`. Los ejemplos usan DYRK1A (6EIF). La muestra incluida tiene siete estructuras de referencia del CSV DrugBank distribuido por admet_ai_custom y sirve para comprobar interfaces.

1. Cree el entorno del orquestador con `conda env create -f environment.yml`. Para probar filtros, cree también el entorno definido por `../MolecularFilters/environment.yml`.
2. Adapte [tools.yaml](../configs/examples/tools.yaml) a sus entornos y rutas. Cada herramienta se ejecuta en su propio repositorio y entorno. Consulte [interfaces y activos](MODULE_INTERFACES.md) para el resto.
3. Compruebe la ruta de evaluación y ranking con el plan de ejecución.

```bash
export DYRK1A_VINA_CONFIG="$PWD/../drug-repurposing/config/vina.json"
conda run -n drug_discovery_pipeline python run_pipeline.py \
  --tools-config configs/examples/tools.yaml \
  --config configs/examples/03_04_repurposing.yaml --dry-run
```

`--dry-run` carga ambos YAML y muestra el plan sin ejecutar procesos científicos. Puede aceptar rutas inexistentes y en modo generación imprime una continuación genérica incluso con `stop_after: generation`. En modo comercial sólo imprime los pasos.

4. Para ejecutar ese ejemplo, repita el comando con `--preflight`, corrija los prerrequisitos que indique y vuelva a ejecutarlo sin esa opción. El preflight comprueba archivos y entornos visibles, pero no carga los checkpoints, verifica todos los índices ni ejecuta cada validación científica del motor.
5. Revise `runs/03_04_repurposing/summary.json`, los logs y `final/candidates_for_chemist.csv`. Un CSV con sólo cabecera es posible si ningún candidato supera el protocolo.

El flujo completo usa dos invocaciones y una aprobación humana. Corra generación y evaluación, revise el CSV del químico y corra búsqueda y reevaluación comercial a partir de las filas que haya aprobado. La presencia en catálogo y el ranking aportan evidencia para la decisión de compra. La confirmación del proveedor y la decisión de compra son manuales. Los comandos están en [Ejemplos](EXAMPLES.md) y el estado por etapa en [Etapas](PIPELINE_STAGES.md).

Cada ejecución debe tener un `run_id` propio. `--runs-root` cambia el directorio padre, que por defecto es `runs` desde el directorio actual. `--resume` reutiliza una ejecución compatible según sus manifiestos y comprobaciones de artefactos. Use otro ID al cambiar las entradas científicas.

## Comprobar y recuperar un run V2

Desde la raíz del checkout, con el entorno del orquestador activo:

```bash
python run_pipeline.py --config configs/experiments/5aan_generate.yaml --dry-run
python run_pipeline.py --config configs/experiments/5aan_generate.yaml --preflight
python run_pipeline.py --config configs/experiments/5aan_generate.yaml --resume
python run_pipeline.py --config configs/experiments/5aan_generate.yaml --resume --retry-failed
```

`--dry-run` imprime el plan. `--preflight` prueba imports ligeros en los entornos seleccionados. `--resume` reutiliza etapas verificadas con las reglas de reanudación existentes. `--resume --retry-failed` autoriza archivar un intento incompleto y lanzar de nuevo la etapa compatible.

En LOVELACE, espere a que terminen los trabajos del checkout que vaya a actualizar. Una vez publicada la revisión probada, ejecute lo siguiente:

```bash
cd /LUSTRE/users/pvaras/DrugDiscoveryPipeline
git status --short --branch
git pull --ff-only origin main
conda activate drug_discovery_pipeline
python run_pipeline.py --config configs/experiments/5aan_generate.yaml \
  --infrastructure configs/infrastructure/lovelace.local.yaml --dry-run
python run_pipeline.py --config configs/experiments/5aan_generate.yaml \
  --infrastructure configs/infrastructure/lovelace.local.yaml --preflight
```

Si el run ya tiene un `workflow.json` compatible, use el mismo YAML, el mismo `run_id` y el mismo perfil al reanudar. Consulte la [referencia rápida](QUICK_REFERENCE.md) si quedó un bloqueo abandonado o necesita localizar los intentos archivados.
