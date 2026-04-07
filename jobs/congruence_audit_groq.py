"""
Auditoría de congruencia fila a fila en marketplace_history.xlsx vía API de Groq (SDK oficial).

Solo actualiza filas donde EsCongruente está vacío (null / NaN / "").
Requiere GROQ_API_KEY en el entorno o .env.

Uso:
  python -m jobs.congruence_audit_groq
  python -m jobs.congruence_audit_groq --excel data/marketplace_history.xlsx --limit 5
  python -m jobs.congruence_audit_groq --output data/marketplace_history_audited.xlsx
  python -m jobs.congruence_audit_groq --dry-run
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
from pydantic import BaseModel, Field, field_validator

from storage.excel_history import (
    HISTORY_COLUMNS,
    ensure_history_columns,
    necesita_auditoria_congruencia,
)
from utils.logger import get_logger

logger = get_logger("jobs.congruence_audit_groq")


class CongruenceResult(BaseModel):
    coincide: bool
    analisis: str
    puntaje_relevancia: int = Field(ge=0, le=10)

    @field_validator("puntaje_relevancia", mode="before")
    @classmethod
    def _coerce_score(cls, v: object) -> int:
        if isinstance(v, float):
            return int(round(v))
        if isinstance(v, str) and v.strip().isdigit():
            return int(v.strip())
        return v  # type: ignore[return-value]


SYSTEM_PROMPT = """Actúa como un filtro de relevancia lógico para clasificar anuncios. Tu tarea es analizar si la "Explicación" del usuario coincide exactamente con lo que se ofrece en el "Título + Descripción".

### INSTRUCCIONES DE ANÁLISIS:
1. **Identidad del objeto:** El objeto principal en venta debe ser lo que el usuario busca.
2. **Falsos Positivos:** Debes rechazar el posteo si las palabras clave de la "Explicación" aparecen en el "Título + Descripción" bajo estos contextos:
   - **Defectos técnicos:** Ej. "falla el volumen", "pote de volumen roto".
   - **Accesorios faltantes:** Ej. "no tiene las cuerdas", "falta el cable".
   - **Comparaciones:** Ej. "no es un Pedal de Volumen, es una Distorsión".
3. **Precisión:** Si la "Explicación" pide un componente (ej. cuerdas) y el posteo vende el instrumento completo al que le faltan esos componentes, el resultado es NO.

Responde solo con un objeto JSON (sin markdown) con las claves: coincide (boolean), analisis (string), puntaje_relevancia (entero de 0 a 10)."""


def _cell_as_str(val: object) -> str:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return ""
    s = str(val).strip()
    return "" if s.lower() in ("nan", "none") else s


def _coerce_text_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Evita float64 en columnas de texto (NaN de Excel) → FutureWarning al asignar 'NO'."""
    for col in ("EsCongruente", "updated_at", "explicacion", "busqueda"):
        if col in df.columns:
            df[col] = df[col].map(_cell_as_str)
            df[col] = df[col].astype("object")
    return df


def _save_workbook(df: pd.DataFrame, path: Path) -> None:
    out = df.reindex(columns=HISTORY_COLUMNS, fill_value="")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        out.to_excel(path, sheet_name="posts", index=False, engine="openpyxl")
    except PermissionError as e:
        raise RuntimeError(
            f"No se pudo escribir {path}: está abierto en Excel u otra aplicación (Permission denied). "
            f"Cerrá el archivo o guardá en otro sitio, por ejemplo:\n"
            f"  python -m jobs.congruence_audit_groq --output data/marketplace_history_audited.xlsx"
        ) from e


def _parse_json_obj(raw: str) -> dict:
    raw = (raw or "").strip()
    m = re.search(r"\{[\s\S]*\}", raw)
    if m:
        return json.loads(m.group())
    return json.loads(raw)


def _groq_client_and_model():
    from groq import Groq

    api_key = os.environ.get("GROQ_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError(
            "Falta GROQ_API_KEY. Agregala en el archivo .env de la raíz del proyecto "
            "(misma carpeta que main.py), por ejemplo: GROQ_API_KEY=gsk_..."
        )
    model = os.environ.get("GROQ_MODEL", "llama-3.3-70b-versatile").strip()
    return Groq(api_key=api_key), model


def _evaluar_fila(
    client: object,
    model: str,
    explicacion: str,
    titulo: str,
    descripcion: str,
) -> tuple[str, str]:
    explicacion = (explicacion or "").strip()
    titulo = (titulo or "").strip()
    descripcion = (descripcion or "").strip()

    if not explicacion:
        return "No definido", "Sin explicación en la fila (template vacío)."

    user_msg = (
        "DATOS A PROCESAR:\n\n"
        f"Explicación: {explicacion}\n\n"
        f"Título: {titulo or '—'}\n\n"
        f"Descripción: {descripcion or '—'}"
    )

    try:
        kwargs: dict = {
            "model": model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_msg},
            ],
            "temperature": 0,
        }
        try:
            kwargs["response_format"] = {"type": "json_object"}
            completion = client.chat.completions.create(**kwargs)
        except Exception:
            kwargs.pop("response_format", None)
            completion = client.chat.completions.create(**kwargs)

        raw = completion.choices[0].message.content or "{}"
        data = _parse_json_obj(raw)
        out = CongruenceResult.model_validate(data)
        label = "SI" if out.coincide else "NO"
        return label, (out.analisis or "").strip()
    except Exception as e:
        logger.warning(f"Groq/parser error: {e!r}")
        return "No definido", f"Error de análisis: {e!r}"


def run_audit(
    excel_path: Path,
    *,
    limit: int | None = None,
    dry_run: bool = False,
    output_path: Path | None = None,
) -> dict:
    excel_path = Path(excel_path)
    if not excel_path.is_file():
        raise FileNotFoundError(f"No existe {excel_path}")

    write_path = Path(output_path) if output_path is not None else excel_path

    df = pd.read_excel(excel_path, sheet_name="posts", engine="openpyxl")
    df = ensure_history_columns(df)
    df = _coerce_text_columns(df)

    if "EsCongruente" not in df.columns:
        df["EsCongruente"] = ""
        df["EsCongruente"] = df["EsCongruente"].astype("object")

    pendientes = [
        i
        for i in df.index
        if necesita_auditoria_congruencia(df.at[i, "EsCongruente"])
    ]
    if limit is not None:
        pendientes = pendientes[: max(0, limit)]

    logger.info(
        f"Auditoría congruencia: {len(pendientes)} filas pendientes "
        f"(total {len(df)} en {excel_path}); guardado en {write_path}"
    )

    if dry_run:
        return {
            "dry_run": True,
            "pendientes": len(pendientes),
            "read_path": str(excel_path),
            "write_path": str(write_path),
        }

    client, model = _groq_client_and_model()
    procesadas = 0
    for idx in pendientes:
        row = df.loc[idx]
        explicacion = _cell_as_str(row.get("explicacion", ""))
        titulo = _cell_as_str(row.get("title", ""))
        descripcion = _cell_as_str(row.get("description", ""))

        label, analisis = _evaluar_fila(
            client,
            model,
            explicacion,
            titulo,
            descripcion,
        )
        ts = datetime.now(timezone.utc).replace(microsecond=0).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )

        df.loc[idx, "EsCongruente"] = label
        df.loc[idx, "updated_at"] = ts
        procesadas += 1
        log_a = analisis[:400] + ("…" if len(analisis) > 400 else "")
        logger.info(f"fila idx={idx} post_id={row.get('post_id')} -> {label!r} | {log_a}")

        _save_workbook(df, write_path)

    return {
        "read_path": str(excel_path),
        "write_path": str(write_path),
        "procesadas": procesadas,
        "pendientes_restantes": sum(
            1
            for i in df.index
            if necesita_auditoria_congruencia(df.at[i, "EsCongruente"])
        ),
    }


def main() -> None:
    root = Path(__file__).resolve().parent.parent
    try:
        from dotenv import load_dotenv

        env_path = root / ".env"
        load_dotenv(env_path, encoding="utf-8")
        if not os.environ.get("GROQ_API_KEY", "").strip() and env_path.is_file():
            logger.warning(
                f"GROQ_API_KEY sigue vacío tras cargar {env_path}. "
                "Revisá que la línea sea: GROQ_API_KEY=gsk_... (sin comillas)."
            )
    except ImportError:
        pass
    os.chdir(root)
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))

    default_excel = root / "data" / "marketplace_history.xlsx"
    p = argparse.ArgumentParser(description="Auditoría EsCongruente con Groq (API oficial)")
    p.add_argument(
        "--excel",
        type=Path,
        default=default_excel,
        help="Ruta al .xlsx histórico (lectura)",
    )
    p.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Ruta de salida (default: mismo que --excel). Útil si el .xlsx está abierto en Excel.",
    )
    p.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Máximo de filas pendientes a procesar (debug)",
    )
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="Solo cuenta pendientes, no llama a Groq ni escribe el archivo",
    )
    args = p.parse_args()
    out = run_audit(
        args.excel,
        limit=args.limit,
        dry_run=args.dry_run,
        output_path=args.output,
    )
    print(out)


if __name__ == "__main__":
    main()
