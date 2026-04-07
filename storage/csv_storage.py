import csv
import re
from datetime import datetime
from pathlib import Path
from typing import Optional

from models.post import MarketplacePost
from config.settings import settings
from utils.logger import get_logger

logger = get_logger(__name__)

# Columnas en orden exacto del CSV de salida
CSV_COLUMNS = [
    "post_id",
    "title",
    "price",
    "price_numeric",
    "location_text",
    "location_detail",
    "normalized_city",
    "distance_km",
    "listed_text",
    "listed_at_estimated",
    "description",
    "seller_name",
    "url",
    "image",
    "scraped_at",
    "scraper_type",
    # Campos aplanados de search_context
    "query",
    "center_location",
    "radius_km",
    "city",
    "days_recent",
]


class CSVStorage:
    """
    Almacenamiento de resultados en archivos CSV.

    Nombrado: {timestamp}_{scraper_type}_{query}.csv
    Ejemplo:  20260404_143022_range_pedal_volumen.csv

    El dict search_context se aplana a columnas individuales para que el CSV
    sea directamente importable en Excel/Sheets sin pasos extra.
    Usa utf-8-sig (BOM) para que Excel lo abra sin problemas de encoding.
    """

    def __init__(self, base_path: Path | None = None):
        self.base_path = base_path or settings.data_path
        self.base_path.mkdir(parents=True, exist_ok=True)

    def save(
        self,
        posts: list[MarketplacePost],
        scraper_type: str,
        query: str,
        metadata: dict | None = None,
    ) -> Path:
        """
        Guarda la lista de posts como CSV.

        Returns:
            Path al archivo creado.
        """
        # %f evita colisión si varias ramas del DAG guardan CSV en el mismo segundo
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        safe_query = re.sub(r"[^\w\-]", "_", query)[:30]
        filename = f"{timestamp}_{scraper_type}_{safe_query}.csv"
        filepath = self.base_path / filename

        with open(filepath, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=CSV_COLUMNS, extrasaction="ignore")
            writer.writeheader()
            for post in posts:
                writer.writerow(self._post_to_row(post))

        logger.info(f"Guardados {len(posts)} posts en CSV: {filepath}")
        return filepath

    @staticmethod
    def _post_to_row(post: MarketplacePost) -> dict:
        """Convierte un MarketplacePost a una fila plana de CSV."""
        ctx = post.search_context or {}

        return {
            "post_id": post.post_id,
            "title": post.title,
            "price": post.price,
            "price_numeric": post.price_numeric if post.price_numeric is not None else "",
            "location_text": post.location_text or "",
            "location_detail": post.location_detail or "",
            "normalized_city": post.normalized_city or "",
            "distance_km": post.distance_km if post.distance_km is not None else "",
            "listed_text": post.listed_text or "",
            "listed_at_estimated": (
                post.listed_at_estimated.isoformat() if post.listed_at_estimated else ""
            ),
            "url": post.url,
            "image": post.image or "",
            "seller_name": post.seller_name or "",
            "description": post.description or "",
            "scraped_at": post.scraped_at.isoformat() if post.scraped_at else "",
            "scraper_type": post.scraper_type,
            # search_context aplanado — cada scraper usa columnas distintas
            "query": ctx.get("query", ""),
            "center_location": ctx.get("center_location", ""),  # range scraper
            "radius_km": ctx.get("radius_km", ""),              # range scraper
            "city": ctx.get("city", ""),                        # city scraper
            "days_recent": ctx.get("days_recent", ""),
        }

    def load(self, filepath: Path) -> list[dict]:
        """Carga un CSV guardado como lista de dicts crudos."""
        rows = []
        with open(filepath, "r", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            for row in reader:
                rows.append(row)
        logger.info(f"Cargadas {len(rows)} filas desde: {filepath}")
        return rows

    def list_files(self, scraper_type: Optional[str] = None) -> list[Path]:
        """Lista todos los CSV guardados, ordenados por fecha descendente."""
        pattern = f"*_{scraper_type}_*.csv" if scraper_type else "*.csv"
        return sorted(self.base_path.glob(pattern), reverse=True)
