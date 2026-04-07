"""
DAG diario: una rama por template en config/templates_busqueda.yaml.

Tasks por rama: precheck → scrape_to_json → write_csv → write_excel → cleanup_run_json
Las ramas mapeadas pueden ejecutarse en paralelo (LocalExecutor); para serializar scrapes,
creá un pool en Airflow con 1 slot y asignalo al operador scrape_to_json.
"""

from __future__ import annotations

import sys
from datetime import datetime, timedelta

from airflow import DAG
from airflow.operators.python import PythonOperator

if "/opt/fbm_scraper" not in sys.path:
    sys.path.insert(0, "/opt/fbm_scraper")

from config.search_templates import list_template_ids  # noqa: E402
from jobs.airflow_steps import (  # noqa: E402
    task_cleanup_run_artifact,
    task_precheck,
    task_scrape_to_json,
    task_write_csv,
    task_write_excel,
)

_TEMPLATE_KWARGS = [{"template_id": tid} for tid in list_template_ids()]
if not _TEMPLATE_KWARGS:
    raise ValueError(
        "config/templates_busqueda.yaml no define ningún template bajo la clave 'templates'."
    )

default_args = {
    "owner": "fbm",
    "depends_on_past": False,
    "email_on_failure": False,
    "email_on_retry": False,
    "retries": 1,
    "retry_delay": timedelta(minutes=10),
}

with DAG(
    dag_id="fbm_marketplace_daily",
    default_args=default_args,
    description=(
        "FB Marketplace: un scrape por template (YAML) → CSV → Excel "
        "(log: logs/fbm_airflow_pipeline.log)"
    ),
    schedule="@daily",
    start_date=datetime(2026, 1, 1),
    catchup=False,
    tags=["marketplace", "fbm"],
) as dag:
    precheck = PythonOperator.partial(
        task_id="precheck",
        python_callable=task_precheck,
    ).expand(op_kwargs=_TEMPLATE_KWARGS)

    scrape_to_json = PythonOperator.partial(
        task_id="scrape_to_json",
        python_callable=task_scrape_to_json,
    ).expand(op_kwargs=_TEMPLATE_KWARGS)

    write_csv = PythonOperator.partial(
        task_id="write_csv",
        python_callable=task_write_csv,
    ).expand(op_kwargs=_TEMPLATE_KWARGS)

    write_excel = PythonOperator.partial(
        task_id="write_excel",
        python_callable=task_write_excel,
    ).expand(op_kwargs=_TEMPLATE_KWARGS)

    cleanup_run_json = PythonOperator.partial(
        task_id="cleanup_run_json",
        python_callable=task_cleanup_run_artifact,
    ).expand(op_kwargs=_TEMPLATE_KWARGS)

    precheck >> scrape_to_json >> write_csv >> write_excel >> cleanup_run_json
