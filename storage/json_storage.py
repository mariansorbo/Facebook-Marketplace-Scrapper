import json
from datetime import datetime
from pathlib import Path
from typing import Optional

from models.post import MarketplacePost
from config.settings import settings
from utils.logger import get_logger

logger = get_logger(__name__)


class JSONStorage:
    """
    Almacenamiento de resultados en archivos JSON.

    Estrategia de nombrado: {timestamp}_{scraper_type}_{query}.json
    Ejemplo: 20240403_143022_range_iphone13.json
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
        Guarda una lista de posts en un archivo JSON.

        Args:
            posts: Lista de MarketplacePost a guardar.
            scraper_type: "range" o "city".
            query: Query de búsqueda (para el nombre del archivo).
            metadata: Metadata adicional para incluir en el archivo.

        Returns:
            Path al archivo creado.
        """
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        safe_query = query.replace(" ", "_").replace("/", "_")[:30]
        filename = f"{timestamp}_{scraper_type}_{safe_query}.json"
        filepath = self.base_path / filename

        payload = {
            "metadata": {
                "scraped_at": datetime.utcnow().isoformat(),
                "scraper_type": scraper_type,
                "query": query,
                "total_posts": len(posts),
                **(metadata or {}),
            },
            "posts": [post.to_dict() for post in posts],
        }

        with open(filepath, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)

        logger.info(f"Guardados {len(posts)} posts en: {filepath}")
        return filepath

    def load(self, filepath: Path) -> list[MarketplacePost]:
        """
        Carga posts desde un archivo JSON guardado previamente.

        Returns:
            Lista de MarketplacePost.
        """
        with open(filepath, "r", encoding="utf-8") as f:
            data = json.load(f)

        posts = [MarketplacePost(**post) for post in data.get("posts", [])]
        logger.info(f"Cargados {len(posts)} posts desde: {filepath}")
        return posts

    def list_files(self, scraper_type: Optional[str] = None) -> list[Path]:
        """Lista todos los archivos de resultados guardados."""
        pattern = f"*_{scraper_type}_*.json" if scraper_type else "*.json"
        return sorted(self.base_path.glob(pattern), reverse=True)
