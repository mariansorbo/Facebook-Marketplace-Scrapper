from typing import Optional

from models.post import MarketplacePost
from normalizers.city_normalizer import CityNormalizer
from utils.geo import GeoUtils
from utils.logger import get_logger

logger = get_logger(__name__)


class LocationFilter:
    """
    Filtra posts por distancia respecto a un punto central.
    Usado exclusivamente por el RangeScraper.

    Estrategia:
    1. Extraer ciudad normalizada del post
    2. Geocodear esa ciudad
    3. Calcular distancia al punto central con Haversine
    4. Incluir si distancia <= radius_km

    Si no se puede geocodear la ciudad: incluir con distance_km = None
    (política conservadora, evitar falsos negativos).
    """

    @classmethod
    def enrich_with_distance(
        cls,
        posts: list[MarketplacePost],
        center_lat: float,
        center_lon: float,
    ) -> list[MarketplacePost]:
        """
        Agrega distance_km a cada post según su normalized_city.
        No filtra, solo enriquece.

        Args:
            posts: Lista de posts.
            center_lat, center_lon: Coordenadas del punto central.

        Returns:
            Lista de posts con distance_km calculado donde fue posible.
        """
        enriched = []
        geocode_cache: dict[str, Optional[tuple[float, float]]] = {}

        for post in posts:
            city = post.normalized_city
            if not city:
                enriched.append(post)
                continue

            if city not in geocode_cache:
                geocode_cache[city] = GeoUtils.geocode(city)

            coords = geocode_cache[city]
            if coords:
                dist = GeoUtils.haversine(center_lat, center_lon, *coords)
                post = post.model_copy(update={"distance_km": round(dist, 2)})
            else:
                logger.debug(f"No se pudo geocodear '{city}' para calcular distancia")

            enriched.append(post)

        return enriched

    @classmethod
    def filter_by_radius(
        cls,
        posts: list[MarketplacePost],
        center_lat: float,
        center_lon: float,
        radius_km: float,
        include_unknown: bool = True,
    ) -> list[MarketplacePost]:
        """
        Filtra posts que estén dentro del radio especificado.

        Args:
            posts: Lista de posts (idealmente ya enriquecidos con distance_km).
            center_lat, center_lon: Coordenadas del punto central.
            radius_km: Radio máximo en km.
            include_unknown: Si True, incluye posts sin coordenadas geocodeables.

        Returns:
            Lista filtrada de posts.
        """
        # Primero enriquecer con distancia si no tienen
        posts_with_dist = cls.enrich_with_distance(posts, center_lat, center_lon)

        filtered = []
        excluded = 0

        for post in posts_with_dist:
            if post.distance_km is None:
                if include_unknown:
                    filtered.append(post)
                else:
                    excluded += 1
            elif post.distance_km <= radius_km:
                filtered.append(post)
            else:
                excluded += 1

        logger.info(
            f"LocationFilter: {len(posts)} posts → {len(filtered)} dentro de {radius_km}km "
            f"(excluidos: {excluded})"
        )
        return filtered
