# Ejemplos y fixture para DYRK1A

Los experimentos V2 se encuentran en [experiments](../experiments/) y los parámetros nativos en [native](../native/). Esta tabla conserva los escenarios del recorrido anterior. Sus rutas históricas enlazan a [legacy/examples](../legacy/examples/).

[EXAMPLES.md](../../docs/EXAMPLES.md) explica los comandos y variables. [CONFIG_REFERENCE.md](../../docs/CONFIG_REFERENCE.md) define las claves y sus defaults. Los repositorios deben estar como directorios hermanos.

| Caso | Archivo y consumidor |
| --- | --- |
| Flujo completo 2–8 | `02_04_generate_to_review.yaml`, revisión humana y `05_08_commercial_approved.yaml` en ese orden. El equipo verifica stock y decide la compra. |
| Generación 2 | `02_generation.yaml` para el orquestador y `dyrk1a_inference.yaml` para PockLigGPT. |
| Generación, screening y ranking 2–4 | `02_04_generate_to_review.yaml`. |
| Screening 3 y ranking 4 con repurposing | `03_04_repurposing.yaml`. El orquestador los ejecuta conjuntamente. |
| Búsqueda 5 y evidencia histórica 6 | `05_search_api.yaml` para la API; la CLI de catálogo usa flags. |
| Reevaluación 7 | `07_commercial_rescreen.yaml` desde un pool comercial existente. |
| Alternativas 5–8 y shortlist de 8 | `05_08_commercial_approved.yaml` desde la salida de revisión de un screening. |
| Sólo docking | `docking_only.vina.json` para la CLI nativa. |
| Sólo Boltz-2 | `boltz_only_6eif.yaml` como plantilla para `run_boltz_only.py`. |
| Sólo SVR | API Python y perfil Vina JSON con SVR activo, sujeto al predictor externo. |
| Filtros/Tox21 y ADMET-AI | `03_filters_tox21.yaml` reproduce el perfil nativo. ADMET-AI usa su propia CLI con flags. |
| Ranking sobre un CSV previo | La API de ranking está disponible sin YAML. La diversidad estructural es propuesta futura. |
| Stock vigente y compra aislados | Propuestas futuras de automatización. La versión actual requiere revisión humana. |

`tools.yaml` describe la infraestructura del orquestador. `dyrk1a_smoke.csv` contiene siete SMILES seleccionados del CSV DrugBank distribuido por admet_ai_custom para probar las interfaces con la configuración de 6EIF.
