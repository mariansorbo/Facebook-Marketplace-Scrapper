"""
Pasos del pipeline Airflow (una task por paso) + logging a archivo y consola.

Logs: logs/fbm_airflow_pipeline.log (además de consola / logs del scheduler).
Prefijo de mensajes: [fbm:STEP] para filtrar en UI de Airflow.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from config.settings import settings
from jobs.daily_scrape import DailyRangeConfig, scrape_posts_async
from models.post import MarketplacePost
from session.manager import SessionManager
from storage.csv_storage import CSVStorage
from storage.excel_history import upsert_posts_excel

_PIPELINE_LOG = settings.logs_path / "fbm_airflow_pipeline.log"
_STEP = "fbm.airflow.pipeline"


def _airflow_context() -> Any:
    """Solo disponible dentro de una task de Airflow."""
    from airflow.operators.python import get_current_context

    return get_current_context()


def _setup_pipeline_logger() -> logging.Logger:
    log = logging.getLogger(_STEP)
    if getattr(log, "_fbm_pipeline_configured", False):
        return log
    log.setLevel(logging.INFO)
    log.propagate = True
    fmt = logging.Formatter(
        "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    _PIPELINE_LOG.parent.mkdir(parents=True, exist_ok=True)
    fh = logging.FileHandler(_PIPELINE_LOG, encoding="utf-8")
    fh.setFormatter(fmt)
    log.addHandler(fh)
    if not any(type(h) is logging.StreamHandler for h in log.handlers):
        sh = logging.StreamHandler(sys.stdout)
        sh.setFormatter(fmt)
        log.addHandler(sh)
    log._fbm_pipeline_configured = True  # type: ignore[attr-defined]
    return log


def _log(step: str, msg: str, level: int = logging.INFO) -> None:
    logger = _setup_pipeline_logger()
    logger.log(level, f"[fbm:{step}] {msg}")


def _project_root() -> Path:
    root = os.environ.get("FBM_PROJECT_ROOT", "").strip()
    if root:
        return Path(root)
    # Airflow monta el repo en /opt/fbm_scraper; en local, padre de jobs/
    return Path(__file__).resolve().parent.parent


def _chdir_project() -> Path:
    root = _project_root()
    os.chdir(root)
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    _log("init", f"cwd={root}")
    return root


def _safe_run_id(context: dict[str, Any]) -> str:
    rid = context.get("dag_run").run_id
    return re.sub(r"[^\w\-.]+", "_", str(rid))[:120]


def _run_json_path(context: dict[str, Any]) -> Path:
    root = _project_root()
    cfg = DailyRangeConfig.from_env()
    slug = re.sub(r"[^\w\-.]+", "_", cfg.template_id)[:50] or "run"
    return root / "data" / "airflow_runs" / f"{_safe_run_id(context)}_{slug}_posts.json"


def _apply_airflow_template(template_id: str | None) -> None:
    if template_id is not None and str(template_id).strip() != "":
        os.environ["FBM_TEMPLATE_ID"] = str(template_id).strip()


def _pull_scrape_json_path(context: dict[str, Any]) -> str | None:
    """
    XCom de scrape_to_json alineado a la rama mapeada (mismo map_index).
    Sin map_index (task no mapeada), pull clásico.
    """
    ti = context["ti"]
    idx = getattr(ti, "map_index", None)
    if idx is not None and idx >= 0:
        return ti.xcom_pull(task_ids="scrape_to_json", map_indexes=idx)
    return ti.xcom_pull(task_ids="scrape_to_json")


def task_precheck(template_id: str | None = None) -> str:
    """
    Verifica cookies y resume configuración. XCom: run_id seguro para trazas.
    Con DAG mapeado, Airflow pasa template_id por rama.
    """
    context = _airflow_context()
    _chdir_project()
    _apply_airflow_template(template_id)
    _log("precheck", "=== inicio precheck ===")
    cfg = DailyRangeConfig.from_env()
    ck = settings.cookies_path
    _log(
        "precheck",
        f"FBM_TEMPLATE_ID={cfg.template_id!r} busqueda={cfg.busqueda!r} "
        f"query={cfg.query!r} location={cfg.center_location!r} radius={cfg.radius_km} "
        f"days_old={cfg.days_old} max={cfg.max_posts}",
    )
    if (cfg.explicacion or "").strip():
        ex = (cfg.explicacion or "").strip()
        if len(ex) > 220:
            ex = ex[:217] + "..."
        _log("precheck", f"explicacion={ex!r}")
    _log("precheck", f"save_csv={cfg.save_csv} excel={cfg.excel_path} no_detail={cfg.no_detail}")
    if not ck.exists():
        _log("precheck", f"FALTA cookies: {ck}", logging.ERROR)
        raise FileNotFoundError(
            f"No existe {ck}. En el host: python main.py --import-edge-session"
        )
    if not SessionManager.cookies_exist():
        _log("precheck", "SessionManager indica que no hay cookies válidas en disco", logging.ERROR)
        raise RuntimeError("cookies/session.json ausente o vacío según SessionManager")
    _log("precheck", f"OK cookies presentes: {ck}")
    _log("precheck", "=== precheck OK ===")
    return _safe_run_id(context)


def task_scrape_to_json(template_id: str | None = None) -> str:
    """
    Scrape → JSON en data/airflow_runs/. XCom: ruta absoluta al JSON.
    """
    context = _airflow_context()
    _chdir_project()
    _apply_airflow_template(template_id)
    _log("scrape", "=== inicio scrape (Playwright + Marketplace) ===")
    cfg = DailyRangeConfig.from_env()
    out_path = _run_json_path(context)
    try:
        posts = asyncio.run(scrape_posts_async(cfg))
    except Exception as e:
        _log("scrape", f"ERROR durante scrape: {e!r}", logging.ERROR)
        raise
    _log("scrape", f"posts obtenidos: {len(posts)}")
    rows = [p.model_dump(mode="json") for p in posts]
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False)
    _log("scrape", f"JSON guardado: {out_path} ({len(rows)} items)")
    _log("scrape", "=== scrape OK ===")
    return str(out_path.resolve())


def _load_posts(json_path: str) -> list[MarketplacePost]:
    p = Path(json_path)
    if not p.is_file():
        raise FileNotFoundError(f"No existe el JSON del run: {p}")
    with open(p, encoding="utf-8") as f:
        raw = json.load(f)
    return [MarketplacePost.model_validate(d) for d in raw]


def task_write_csv(template_id: str | None = None) -> str | None:
    context = _airflow_context()
    _chdir_project()
    _apply_airflow_template(template_id)
    _log("csv", "=== inicio export CSV ===")
    ti = context["ti"]
    json_path = ti.xcom_pull(task_ids="scrape_to_json")
    if not json_path:
        _log("csv", "ERROR: sin XCom de scrape_to_json", logging.ERROR)
        raise RuntimeError("XCom vacío desde scrape_to_json")
    cfg = DailyRangeConfig.from_env()
    if not cfg.save_csv:
        _log("csv", "omitido (FBM_SAVE_CSV desactivado)")
        return None
    try:
        posts = _load_posts(json_path)
    except Exception as e:
        _log("csv", f"ERROR leyendo JSON: {e!r}", logging.ERROR)
        raise
    storage = CSVStorage()
    path = storage.save(posts, scraper_type="range", query=cfg.query)
    _log("csv", f"CSV guardado: {path}")
    _log("csv", "=== csv OK ===")
    return str(path)


def task_write_excel(template_id: str | None = None) -> str | None:
    context = _airflow_context()
    _chdir_project()
    _apply_airflow_template(template_id)
    _log("excel", "=== inicio upsert Excel ===")
    json_path = _pull_scrape_json_path(context)
    if not json_path:
        _log("excel", "ERROR: sin XCom de scrape_to_json", logging.ERROR)
        raise RuntimeError("XCom vacío desde scrape_to_json")
    cfg = DailyRangeConfig.from_env()
    if not cfg.excel_path:
        _log("excel", "omitido (sin ruta Excel)")
        return None
    try:
        posts = _load_posts(json_path)
    except Exception as e:
        _log("excel", f"ERROR leyendo JSON: {e!r}", logging.ERROR)
        raise
    try:
        path = upsert_posts_excel(
            posts,
            cfg.excel_path,
            run_time=datetime.utcnow(),
            busqueda=cfg.busqueda,
            explicacion=cfg.explicacion,
        )
    except Exception as e:
        _log("excel", f"ERROR upsert Excel: {e!r}", logging.ERROR)
        raise
    _log("excel", f"Excel actualizado: {path}")
    _log("excel", "=== excel OK ===")
    return str(path)


def task_cleanup_run_artifact(template_id: str | None = None) -> None:
    """Borra el JSON intermedio salvo FBM_KEEP_RUN_JSON=1."""
    context = _airflow_context()
    _chdir_project()
    _apply_airflow_template(template_id)
    _log("cleanup", "=== inicio cleanup ===")
    if os.environ.get("FBM_KEEP_RUN_JSON", "").lower() in ("1", "true", "yes"):
        _log("cleanup", "FBM_KEEP_RUN_JSON activo: no se borra el JSON")
        return
    json_path = _pull_scrape_json_path(context)
    if json_path and Path(json_path).is_file():
        Path(json_path).unlink()
        _log("cleanup", f"eliminado: {json_path}")
    _log("cleanup", "=== cleanup OK ===")
