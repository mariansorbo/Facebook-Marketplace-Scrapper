from datetime import datetime, timedelta
from typing import Optional

from models.post import MarketplacePost
from utils.logger import get_logger

logger = get_logger(__name__)


class DateFilter:
    """
    Filtra posts por recencia basándose en listed_at_estimated.

    Comportamiento cuando listed_at_estimated es None:
    - Por defecto: INCLUIR el post (política conservadora: no descartar lo que no podemos verificar)
    - Opcionalmente: EXCLUIR con include_unknown=False
    """

    @staticmethod
    def filter(
        posts: list[MarketplacePost],
        days_recent: Optional[int],
        reference_time: datetime | None = None,
        include_unknown: bool = True,
    ) -> list[MarketplacePost]:
        """
        Filtra posts que sean más recientes que `days_recent` días.

        Args:
            posts: Lista de posts a filtrar.
            days_recent: Número de días. None = sin filtro (retorna todos).
            reference_time: Tiempo de corte (default: utcnow).
            include_unknown: Si True, incluye posts cuya fecha no se pudo determinar.

        Returns:
            Lista filtrada de posts.
        """
        if not days_recent:
            return posts

        cutoff = (reference_time or datetime.utcnow()) - timedelta(days=days_recent)
        filtered = []
        excluded = 0

        for post in posts:
            if post.listed_at_estimated is None:
                if include_unknown:
                    filtered.append(post)
                else:
                    excluded += 1
            elif post.listed_at_estimated >= cutoff:
                filtered.append(post)
            else:
                excluded += 1

        logger.debug(
            f"DateFilter: {len(posts)} posts → {len(filtered)} dentro de {days_recent}d "
            f"(excluidos: {excluded})"
        )
        return filtered

    @staticmethod
    def filter_by_cutoff(
        posts: list[MarketplacePost],
        cutoff: datetime,
        include_unknown: bool = True,
    ) -> list[MarketplacePost]:
        """Filtra posts posteriores a un datetime específico de corte."""
        return [
            p for p in posts
            if p.listed_at_estimated is None and include_unknown
            or (p.listed_at_estimated is not None and p.listed_at_estimated >= cutoff)
        ]
