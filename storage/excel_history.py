"""

Histórico en Excel por post_id: una fila por anuncio, último snapshot + first/last seen.

"""



from __future__ import annotations



from datetime import datetime

from pathlib import Path

from typing import Any



import pandas as pd



from models.post import MarketplacePost

from storage.csv_storage import CSV_COLUMNS, CSVStorage

from utils.logger import get_logger



logger = get_logger(__name__)



HISTORY_EXTRA = ["first_seen_at", "last_seen_at"]

# Tras post_id: busqueda, explicacion (template), auditoría Groq, updated_at del análisis

HISTORY_META = ["busqueda", "explicacion", "EsCongruente", "updated_at"]

HISTORY_COLUMNS = CSV_COLUMNS[:1] + HISTORY_META + CSV_COLUMNS[1:] + HISTORY_EXTRA





def _normalize_busqueda(val: Any) -> str:

    if val is None or (isinstance(val, float) and pd.isna(val)):

        return ""

    return str(val).strip()





def _row_key(d: dict[str, Any]) -> tuple[str, str]:

    return (str(d.get("post_id", "")).strip(), _normalize_busqueda(d.get("busqueda")))





def ensure_history_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Garantiza columnas del histórico (migración de .xlsx viejos)."""
    for col in HISTORY_COLUMNS:
        if col not in df.columns:
            df[col] = ""
    return df





def _snapshot_row(

    post: MarketplacePost,

    first_seen: str,

    last_seen: str,

    busqueda: str,

    explicacion: str,

) -> dict[str, Any]:

    r = CSVStorage._post_to_row(post)

    r["busqueda"] = busqueda

    r["explicacion"] = explicacion

    r["EsCongruente"] = ""

    r["updated_at"] = ""

    r["first_seen_at"] = first_seen

    r["last_seen_at"] = last_seen

    return r





def _normalize_first_seen(val: Any, run_iso: str) -> str:

    if val is None or (isinstance(val, float) and pd.isna(val)):

        return run_iso

    s = str(val).strip()

    return s if s else run_iso





def upsert_posts_excel(

    posts: list[MarketplacePost],

    excel_path: Path,

    run_time: datetime | None = None,

    busqueda: str = "",

    explicacion: str = "",

) -> Path:

    """

    Upsert por (post_id, busqueda). Conserva EsCongruente / updated_at si ya estaban definidos.



    Returns:

        Path al .xlsx escrito.

    """

    excel_path = Path(excel_path)

    excel_path.parent.mkdir(parents=True, exist_ok=True)

    run_time = run_time or datetime.utcnow()

    run_iso = run_time.replace(microsecond=0).isoformat() + "Z"



    if not posts:

        logger.warning("upsert_posts_excel: lista vacía; no se actualiza el histórico")

        if not excel_path.exists():

            pd.DataFrame(columns=HISTORY_COLUMNS).to_excel(

                excel_path, sheet_name="posts", index=False, engine="openpyxl"

            )

        return excel_path



    if not excel_path.exists():

        rows = [

            _snapshot_row(p, run_iso, run_iso, busqueda, explicacion) for p in posts

        ]

        pd.DataFrame(rows).reindex(columns=HISTORY_COLUMNS, fill_value="").to_excel(

            excel_path, sheet_name="posts", index=False, engine="openpyxl"

        )

        logger.info(f"Excel histórico creado: {excel_path} ({len(rows)} filas)")

        return excel_path



    old = pd.read_excel(excel_path, sheet_name="posts", engine="openpyxl")

    old = ensure_history_columns(old)



    by_key: dict[tuple[str, str], dict[str, Any]] = {}

    for _, r in old.iterrows():

        d = r.to_dict()

        key = _row_key(d)

        if key[0]:

            by_key[key] = d



    for p in posts:

        pid = str(p.post_id)

        snap = CSVStorage._post_to_row(p)

        snap["busqueda"] = busqueda

        snap["explicacion"] = explicacion

        key = (pid, _normalize_busqueda(busqueda))

        if key in by_key:

            prev = by_key[key]

            first = _normalize_first_seen(prev.get("first_seen_at"), run_iso)

            merged = {**prev, **snap}

            merged["first_seen_at"] = first

            merged["last_seen_at"] = run_iso

            merged["busqueda"] = busqueda

            merged["explicacion"] = explicacion

            # No pisar auditoría Groq ya resuelta

            ec_prev = prev.get("EsCongruente")

            ua_prev = prev.get("updated_at")

            if _es_congruente_tiene_valor(ec_prev):

                merged["EsCongruente"] = _cell_str(ec_prev)

                merged["updated_at"] = _cell_str(ua_prev)

            else:

                merged["EsCongruente"] = _cell_str(merged.get("EsCongruente", ""))

                merged["updated_at"] = _cell_str(merged.get("updated_at", ""))

            by_key[key] = merged

        else:

            snap["first_seen_at"] = run_iso

            snap["last_seen_at"] = run_iso

            snap["EsCongruente"] = ""

            snap["updated_at"] = ""

            by_key[key] = snap



    out = pd.DataFrame(list(by_key.values()))

    out = ensure_history_columns(out)

    out = out.reindex(columns=HISTORY_COLUMNS, fill_value="")

    out.to_excel(excel_path, sheet_name="posts", index=False, engine="openpyxl")

    logger.info(

        f"Excel histórico actualizado: {excel_path} "

        f"({len(posts)} del run, {len(out)} filas totales)"

    )

    return excel_path





def _cell_str(val: Any) -> str:

    if val is None or (isinstance(val, float) and pd.isna(val)):

        return ""

    return str(val).strip()





def _es_congruente_tiene_valor(val: Any) -> bool:

    s = _cell_str(val).lower()

    if not s:

        return False

    if s in ("null", "nan", "none"):

        return False

    return True





def necesita_auditoria_congruencia(val: Any) -> bool:

    """True si la fila debe procesarse con Groq (sin valor en EsCongruente)."""

    return not _es_congruente_tiene_valor(val)


