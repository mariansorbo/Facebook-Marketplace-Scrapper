"""
Carga de plantillas desde config/templates_busqueda.yaml + fusión con variables FBM_*.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml

from utils.logger import get_logger

logger = get_logger(__name__)

TEMPLATES_FILE = Path(__file__).resolve().parent / "templates_busqueda.yaml"


def _str_merge(env_key: str, template_val: str) -> str:
    raw = os.environ.get(env_key)
    if raw is not None and str(raw).strip() != "":
        return str(raw).strip()
    return template_val


def _int_merge(env_key: str, template_val: int) -> int:
    raw = os.environ.get(env_key, "").strip()
    return int(raw) if raw else template_val


def _bool_merge(env_key: str, template_val: bool) -> bool:
    raw = os.environ.get(env_key)
    if raw is None or str(raw).strip() == "":
        return template_val
    return str(raw).strip().lower() in ("1", "true", "yes")


def load_template_block(template_id: str) -> dict[str, Any]:
    if not TEMPLATES_FILE.is_file():
        raise FileNotFoundError(f"No existe {TEMPLATES_FILE}")

    with open(TEMPLATES_FILE, encoding="utf-8") as f:
        doc = yaml.safe_load(f)

    if not isinstance(doc, dict) or "templates" not in doc:
        raise ValueError(f"YAML inválido: falta clave raíz 'templates' en {TEMPLATES_FILE}")

    templates = doc["templates"]
    if not isinstance(templates, dict):
        raise ValueError("'templates' debe ser un mapa id → parámetros")

    if template_id not in templates:
        valid = ", ".join(sorted(templates.keys()))
        raise KeyError(
            f"FBM_TEMPLATE_ID={template_id!r} no existe. IDs válidos: {valid}"
        )

    block = templates[template_id]
    if not isinstance(block, dict):
        raise ValueError(f"Template {template_id!r} debe ser un objeto YAML")

    return block


def list_template_ids() -> list[str]:
    """IDs definidos bajo `templates:` en templates_busqueda.yaml (orden estable)."""
    if not TEMPLATES_FILE.is_file():
        raise FileNotFoundError(f"No existe {TEMPLATES_FILE}")

    with open(TEMPLATES_FILE, encoding="utf-8") as f:
        doc = yaml.safe_load(f)

    if not isinstance(doc, dict) or "templates" not in doc:
        raise ValueError(f"YAML inválido: falta 'templates' en {TEMPLATES_FILE}")

    templates = doc["templates"]
    if not isinstance(templates, dict):
        raise ValueError("'templates' debe ser un mapa id → parámetros")

    return sorted(templates.keys())


def resolve_excel_path(project_root: Path, template_block: dict[str, Any]) -> Path:
    ev = os.environ.get("FBM_EXCEL_PATH", "").strip()
    if ev:
        p = Path(ev)
        return p if p.is_absolute() else (project_root / p)

    rel = (template_block.get("excel_path") or "").strip()
    if rel:
        p = Path(rel)
        return p if p.is_absolute() else (project_root / p)

    return project_root / "data" / "marketplace_history.xlsx"


def merge_daily_config(project_root: Path) -> dict[str, Any]:
    """
    template_id desde FBM_TEMPLATE_ID (default: default).
    Campos FBM_* en el entorno pisan al template.
    """
    template_id = os.environ.get("FBM_TEMPLATE_ID", "default").strip() or "default"
    t = load_template_block(template_id)

    query = _str_merge("FBM_QUERY", str(t.get("query", "")))
    center = _str_merge("FBM_LOCATION", str(t.get("center_location", "")))
    if not query or not center:
        raise ValueError(
            f"Template {template_id!r}: faltan query o center_location "
            "(en YAML o vía FBM_QUERY / FBM_LOCATION)"
        )

    raw_busqueda = t.get("busqueda")
    if raw_busqueda is None or str(raw_busqueda).strip() == "":
        default_busqueda = template_id
    else:
        default_busqueda = str(raw_busqueda).strip()
    busqueda = _str_merge("FBM_BUSQUEDA", default_busqueda)

    default_explicacion = str(t.get("explicacion") or "").strip()
    explicacion = _str_merge("FBM_EXPLICACION", default_explicacion)

    cfg = {
        "template_id": template_id,
        "busqueda": busqueda,
        "explicacion": explicacion,
        "query": query,
        "center_location": center,
        "radius_km": _int_merge("FBM_RADIUS", int(t.get("radius_km", 15))),
        "days_old": _int_merge("FBM_DAYS_OLD", int(t.get("days_old", 1))),
        "max_posts": _int_merge("FBM_MAX", int(t.get("max_posts", 50))),
        "no_detail": _bool_merge("FBM_NO_DETAIL", bool(t.get("no_detail", False))),
        "sequential": _bool_merge("FBM_SEQUENTIAL", bool(t.get("sequential", False))),
        "concurrency": _int_merge("FBM_CONCURRENCY", int(t.get("concurrency", 4))),
        "save_csv": _bool_merge("FBM_SAVE_CSV", bool(t.get("save_csv", True))),
        "preview_table": _bool_merge("FBM_PREVIEW", bool(t.get("preview_table", False))),
        "excel_path": resolve_excel_path(project_root, t),
    }

    logger.info(
        f"Config búsqueda: template_id={template_id!r} busqueda={cfg['busqueda']!r} "
        f"query={cfg['query']!r} ubicación={cfg['center_location']!r} "
        f"radio={cfg['radius_km']}km days_old={cfg['days_old']} max={cfg['max_posts']}"
    )
    return cfg
