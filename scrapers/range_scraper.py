from datetime import datetime
from typing import Optional

from playwright.async_api import BrowserContext

from config.settings import settings
from models.inputs import RangeSearchInput
from models.post import MarketplacePost
from scrapers.base_scraper import BaseScraper
from filters.date_filter import DateFilter
from filters.location_filter import LocationFilter
from filters.deduplicator import Deduplicator
from utils.geo import GeoUtils
from utils.logger import get_logger

logger = get_logger(__name__)


class RangeScraper(BaseScraper):
    """
    Scraper de Facebook Marketplace por rango geográfico.

    Flujo:
    1. Geocodear center_location → (lat, lon)
    2. Construir URL con lat/lon/radius/daysSinceListed
    3. Navegar, scrollear, extraer posts
    4. Enriquecer posts con distance_km (best-effort por ciudad normalizada)
    5. Aplicar filtro de distancia post-scraping (safety net)
    6. Aplicar filtro de fecha
    7. Deduplicar
    8. Retornar lista final

    Limitaciones conocidas:
    - FB puede ignorar los params de lat/lon/radius si no los reconoce para la zona
    - El location_text de cada post es inconsistente (puede ser solo la provincia)
    - El geocoding de ciudades pequeñas puede fallar con Nominatim
    - daysSinceListed en la URL puede no funcionar siempre → siempre filtrar en código
    """

    def __init__(self, context: BrowserContext):
        super().__init__(context)

    async def scrape(
        self,
        input: RangeSearchInput,
        fetch_details: bool = True,
        parallel: bool = True,
        max_concurrent: int = 4,
    ) -> list[MarketplacePost]:
        """
        Ejecuta el scraping por rango.

        Args:
            input: Parámetros de búsqueda validados.

        Returns:
            Lista de MarketplacePost dentro del radio, ordenados por distancia ascendente.
        """
        logger.info(
            f"RangeScraper iniciado: query='{input.query}', "
            f"center='{input.center_location}', radius={input.radius_km}km, "
            f"days_recent={input.days_recent}, max_posts={input.max_posts}"
        )

        # 1. Geocodear ubicación central
        center_coords = GeoUtils.geocode(input.center_location)
        if center_coords is None:
            raise ValueError(
                f"No se pudo geocodear la ubicación central: '{input.center_location}'. "
                f"Verificá el nombre o usá una ciudad más grande cercana."
            )

        center_lat, center_lon = center_coords
        logger.info(f"Centro geocodeado: {input.center_location} → ({center_lat}, {center_lon})")

        # 2. Construir URL
        url = self._build_marketplace_url(
            query=input.query,
            latitude=center_lat,
            longitude=center_lon,
            radius_km=input.radius_km,
            days_recent=input.days_recent,
        )

        search_context = {
            "query": input.query,
            "center_location": input.center_location,
            "center_lat": center_lat,
            "center_lon": center_lon,
            "radius_km": input.radius_km,
            "days_recent": input.days_recent,
            "max_posts": input.max_posts,
        }

        # 3. Navegar y extraer posts
        page = await self._new_page()
        try:
            ok = await self._navigate(page, url)
            if not ok:
                logger.error("Navegación fallida. Retornando lista vacía.")
                return []

            # Scroll para cargar hasta max_posts
            await self._scroll_to_load_posts(page, input.max_posts)

            # Extraer posts raw
            posts = await self._extract_posts_from_page(
                page,
                max_posts=input.max_posts * 2,  # Extraer más para compensar el filtrado posterior
                scraper_type="range",
                search_context=search_context,
            )
        finally:
            await page.close()

        logger.info(f"Posts extraídos antes de filtrar: {len(posts)}")

        # 4. Enriquecer con distancia y filtrar por radio
        posts = LocationFilter.filter_by_radius(
            posts,
            center_lat=center_lat,
            center_lon=center_lon,
            radius_km=input.radius_km,
            include_unknown=True,  # No descartar posts cuya ciudad no se puede geocodear
        )

        # 5. Filtrar por fecha
        posts = DateFilter.filter(posts, days_recent=input.days_recent)

        # 6. Deduplicar
        posts = Deduplicator.deduplicate(posts)

        # 7. Ordenar por distancia (None al final) y truncar
        posts.sort(
            key=lambda p: (p.distance_km is None, p.distance_km or 0)
        )
        posts = posts[: input.max_posts]

        # 8. Enriquecer con datos de cada página de detalle
        if fetch_details and posts:
            logger.info(f"Iniciando scraping de detalle para {len(posts)} posts...")
            if parallel:
                posts, _ = await self.enrich_parallel(posts, max_concurrent=max_concurrent)
            else:
                posts, _ = await self.enrich_sequential(posts)
            # La página de detalle suele tener "hace X" más fiable que la card
            if input.days_recent:
                before = len(posts)
                posts = DateFilter.filter(posts, days_recent=input.days_recent)
                if before != len(posts):
                    logger.info(
                        f"Filtro de fecha post-detalle: {before} → {len(posts)} posts"
                    )

        logger.info(
            f"RangeScraper finalizado: {len(posts)} posts dentro de "
            f"{input.radius_km}km de '{input.center_location}'"
        )

        return posts
