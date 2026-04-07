from models.post import MarketplacePost
from utils.logger import get_logger

logger = get_logger(__name__)


class Deduplicator:
    """
    Elimina posts duplicados de una lista.

    Criterio principal: post_id (extraído de la URL).
    Un mismo post puede aparecer en múltiples búsquedas de ciudades
    (especialmente en zonas limítrofes entre ciudades).

    Política de resolución: mantener la primera ocurrencia en el orden de la lista.
    Si se necesita priorizar por ciudad, ordenar la lista antes de deduplicar.
    """

    @staticmethod
    def deduplicate(posts: list[MarketplacePost]) -> list[MarketplacePost]:
        """
        Elimina duplicados por post_id. Mantiene primera ocurrencia.

        Args:
            posts: Lista de posts, potencialmente con duplicados.

        Returns:
            Lista deduplicada preservando el orden.
        """
        seen: dict[str, MarketplacePost] = {}
        duplicates = 0

        for post in posts:
            if post.post_id not in seen:
                seen[post.post_id] = post
            else:
                duplicates += 1

        if duplicates:
            logger.info(f"Deduplicator: eliminados {duplicates} posts duplicados")

        return list(seen.values())

    @staticmethod
    def deduplicate_by_url(posts: list[MarketplacePost]) -> list[MarketplacePost]:
        """
        Fallback: deduplicar por URL cuando no hay post_id disponible.
        """
        seen: set[str] = set()
        result = []
        duplicates = 0

        for post in posts:
            key = post.url.rstrip("/").split("?")[0]  # normalizar URL
            if key not in seen:
                seen.add(key)
                result.append(post)
            else:
                duplicates += 1

        if duplicates:
            logger.info(f"Deduplicator (by URL): eliminados {duplicates} posts duplicados")

        return result

    @staticmethod
    def count_duplicates(posts: list[MarketplacePost]) -> int:
        """Retorna el número de posts duplicados sin modificar la lista."""
        ids = [p.post_id for p in posts]
        return len(ids) - len(set(ids))
