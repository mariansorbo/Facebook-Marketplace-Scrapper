# Actualización del proyecto — resumen de cambios

Documento generado para describir las mejoras y archivos nuevos relacionados con **plantillas de búsqueda**, **histórico en Excel**, **Airflow (mapeo por template)** y **auditoría de congruencia con Groq**.

---

## 1. Plantillas de búsqueda (`config/templates_busqueda.yaml`)

- Archivo YAML con clave raíz `templates:`: cada **id** define parámetros del scraper por rango (`query`, `center_location`, `radius_km`, `days_old`, `max_posts`, flags de detalle/CSV, etc.).
- Campos de texto para trazabilidad:
  - **`busqueda`**: etiqueta que se guarda en el Excel histórico (columna homónima). Si se omite, se usa el id del template.
  - **`explicacion`**: nota legible sobre el propósito de la búsqueda (logs y contexto para la auditoría Groq).
- Variables de entorno `FBM_*` **pisan** los valores del template cuando están definidas y no vacías.

**Archivos relacionados**

- `config/search_templates.py`: carga YAML, `merge_daily_config()`, `list_template_ids()`.
- `jobs/daily_scrape.py`: `DailyRangeConfig` incluye `template_id`, `busqueda`, `explicacion` y demás campos fusionados desde el template + env.

---

## 2. Docker Compose y variables

- `FBM_TEMPLATE_ID` y overrides opcionales (`FBM_QUERY`, `FBM_LOCATION`, `FBM_BUSQUEDA`, `FBM_EXPLICACION`, etc.) con valores por defecto vacíos en compose para que mande el template salvo override en `.env`.
- `.env.example` actualizado con comentarios sobre templates, DAG y Groq.

---

## 3. Histórico Excel (`storage/excel_history.py`)

- Columnas en orden lógico tras `post_id`:
  - **`busqueda`**, **`explicacion`**, **`EsCongruente`**, **`updated_at`**
  - resto de columnas alineadas al CSV del scraper
  - **`first_seen_at`**, **`last_seen_at`**
- **Clave de upsert:** `(post_id, busqueda)` — el mismo anuncio puede aparecer en varias búsquedas sin pisarse.
- Nuevos scrapes actualizan **`explicacion`**; si **`EsCongruente`** ya tiene valor (`SI`, `NO`, `No definido`, etc.), **no se borra** en upserts posteriores (ni `updated_at` de la auditoría).
- `ensure_history_columns()`: añade columnas faltantes al leer `.xlsx` antiguos.
- `necesita_auditoria_congruencia()`: indica si falta evaluar `EsCongruente` (vacío / NaN).

`upsert_posts_excel(..., busqueda=..., explicacion=...)` — usado desde `jobs/daily_scrape.py` y `jobs/airflow_steps.py`.

---

## 4. Apache Airflow — una rama por template

- DAG `airflow/dags/fbm_marketplace_daily.py`: **dynamic task mapping** (`PythonOperator.partial(...).expand(op_kwargs=...)`) con un elemento por cada id devuelto por `list_template_ids()`.
- Cada rama ejecuta: `precheck → scrape_to_json → write_csv → write_excel → cleanup_run_json`.
- Cada task recibe **`template_id`** y fija `FBM_TEMPLATE_ID` en el entorno (`_apply_airflow_template` en `jobs/airflow_steps.py`).
- JSON intermedio por rama: nombre de archivo incluye el id del template para no chocar entre ramas.
- **Corrección XCom:** `_pull_scrape_json_path()` usa `map_indexes=ti.map_index` al leer el XCom de `scrape_to_json` (evita fallos en `write_csv` / `write_excel` / `cleanup` con tareas mapeadas).

**CSV:** `storage/csv_storage.py` añade **microsegundos** al timestamp del nombre de archivo para reducir colisiones si varias ramas escriben en el mismo segundo.

---

## 5. Ejecución local sin Airflow

- `python -m jobs.daily_scrape`: un template (según `FBM_TEMPLATE_ID` o `.env`); carga `.env` con `load_dotenv` al iniciar `main()`.
- `python -m jobs.daily_scrape --all-templates`: recorre **todos** los ids del YAML en serie; CSV + Excel por template; **preview Rich al final** con columna **BUSQUEDA** (y por template en filas distintas).
- `python -m jobs.daily_scrape --all-templates --no-preview`: sin tabla al final.
- `main.py`: `_print_posts_summary(..., busqueda_labels=...)` muestra la columna **BUSQUEDA** cuando la lista tiene la misma longitud que los posts; con `FBM_PREVIEW=1` en un solo template se repite la etiqueta `busqueda` en todas las filas del preview.

---

## 6. Auditoría de congruencia con Groq (`jobs/congruence_audit_groq.py`)

- **No ejecuta scraping:** solo lee el `.xlsx`, fila por fila, filas con **`EsCongruente` vacío**.
- Usa el **SDK oficial `groq`** (se abandonó LangChain aquí para evitar conflictos con instalaciones globales de `langchain` 1.x).
- Prompt alineado con criterios de relevancia (objeto buscado vs título/descripción, falsos positivos, etc.); respuesta JSON → `SI` / `NO` / `No definido` si falla el parseo o no hay `explicacion`.
- Requisitos: `GROQ_API_KEY` (y opcional `GROQ_MODEL`) en **`.env`** en la raíz del proyecto.
- **Coerción de columnas** a texto para evitar `FutureWarning` y errores de dtype al escribir `EsCongruente` / `updated_at`.
- Si Excel está **abierto en Windows** y bloquea el archivo: error claro o uso de **`--output ruta.xlsx`** para guardar en otro fichero.
- Dependencias: `groq` en `requirements.txt` y `requirements-airflow.txt` (eliminados `langchain-core` / `langchain-groq` del flujo de auditoría).

Comandos útiles:

```bash
python -m jobs.congruence_audit_groq --dry-run
python -m jobs.congruence_audit_groq --limit 5
python -m jobs.congruence_audit_groq --output data/marketplace_history_audited.xlsx
```

---

## 7. Archivo `.env`

- Creado en la raíz del proyecto (listado en `.gitignore`) para secretos y ajustes locales; **`GROQ_API_KEY`** debe ir ahí, **no** en `.env.example`.
- `.env.example` permanece como plantilla sin claves reales.

---

## 8. Orden recomendado de uso

1. Scrape (local o Airflow) → upsert en `data/marketplace_history.xlsx` con `busqueda` y `explicacion`.
2. Cerrar el Excel si se va a sobrescribir el mismo archivo (o usar `--output`).
3. `python -m jobs.congruence_audit_groq` → completa `EsCongruente` y `updated_at` solo donde corresponda.

---

## Archivos tocados o nuevos (referencia rápida)

| Área | Archivos |
|------|-----------|
| Templates | `config/templates_busqueda.yaml`, `config/search_templates.py` |
| Excel histórico | `storage/excel_history.py` |
| Job diario / CLI | `jobs/daily_scrape.py` |
| Airflow | `airflow/dags/fbm_marketplace_daily.py`, `jobs/airflow_steps.py` |
| CSV | `storage/csv_storage.py` |
| Preview | `main.py` |
| Groq | `jobs/congruence_audit_groq.py` |
| Deps | `requirements.txt`, `requirements-airflow.txt` |
| Infra / doc | `docker-compose.yaml`, `.env.example`, `.env` (local) |

Si algo no coincide con tu copia del repo, revisá el historial de Git en esas rutas.
