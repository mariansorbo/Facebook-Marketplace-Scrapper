import asyncio
from datetime import datetime

from playwright.async_api import BrowserContext

from config.settings import settings
from models.inputs import CitySearchInput
from models.post import MarketplacePost
from scrapers.base_scraper import BaseScraper
from filters.date_filter import DateFilter
from filters.deduplicator import Deduplicator
from normalizers.city_normalizer import CityNormalizer
from utils.logger import get_logger

logger = get_logger(__name__)


class CityScraper(BaseScraper):
    """
    Scraper de Facebook Marketplace por lista de ciudades específicas.

    Flujo por cada ciudad:
    1. Resolver slug de FB para la ciudad
    2. Construir URL con slug/query/daysSinceListed
    3. Navegar, scrollear, extraer posts
    4. Agregar normalized_city a cada post

    Flujo global:
    5. Agregar todos los resultados
    6. Deduplicar por post_id (posts en ciudades limítrofes pueden aparecer duplicados)
    7. Aplicar filtro de fecha
    8. Aplicar cap global si max_posts_total está definido
    9. Retornar lista final

    Estrategia de búsqueda:
    Una búsqueda independiente por ciudad (Opción A).
    Justificación: FB filtra por ciudad de forma más precisa via slug que via radio.
    El overhead de múltiples requests es manejable con delays entre ciudades.
    """

    def __init__(self, context: BrowserContext):
        super().__init__(context)

    async def scrape(
        self,
        input: CitySearchInput,
        fetch_details: bool = True,
        parallel: bool = True,
        max_concurrent: int = 4,
    ) -> list[MarketplacePost]:
        """
        Ejecuta el scraping por lista de ciudades.

        Args:
            input: Parámetros de búsqueda validados.

        Returns:
            Lista combinada y deduplicada de posts de todas las ciudades.
        """
        logger.info(
            f"CityScraper iniciado: query='{input.query}', "
            f"ciudades={input.cities}, days_recent={input.days_recent}, "
            f"max_per_city={input.max_posts_per_city}"
        )

        all_posts: list[MarketplacePost] = []

        for i, city in enumerate(input.cities):
            logger.info(f"Scrapeando ciudad {i+1}/{len(input.cities)}: '{city}'")

            try:
                city_posts = await self._scrape_city(city, input)
                all_posts.extend(city_posts)
                logger.info(f"Ciudad '{city}': {len(city_posts)} posts obtenidos")
            except Exception as e:
                logger.error(f"Error scrapeando ciudad '{city}': {e}", exc_info=True)

            # Delay entre ciudades para no disparar rate limiting
            if i < len(input.cities) - 1:
                logger.debug(f"Esperando {settings.inter_city_delay}s antes de la próxima ciudad...")
                await asyncio.sleep(settings.inter_city_delay)

        logger.info(f"Total posts antes de deduplicar: {len(all_posts)}")

        # Deduplicar entre ciudades
        all_posts = Deduplicator.deduplicate(all_posts)
        logger.info(f"Posts después de deduplicar: {len(all_posts)}")

        # Filtrar por fecha
        all_posts = DateFilter.filter(all_posts, days_recent=input.days_recent)
        logger.info(f"Posts después de filtro de fecha: {len(all_posts)}")

        # Cap global
        if input.max_posts_total is not None:
            all_posts = all_posts[: input.max_posts_total]

        # Enriquecer con datos de cada página de detalle
        if fetch_details and all_posts:
            logger.info(f"Iniciando scraping de detalle para {len(all_posts)} posts...")
            if parallel:
                all_posts, _ = await self.enrich_parallel(all_posts, max_concurrent=max_concurrent)
            else:
                all_posts, _ = await self.enrich_sequential(all_posts)
            if input.days_recent:
                before = len(all_posts)
                all_posts = DateFilter.filter(all_posts, days_recent=input.days_recent)
                if before != len(all_posts):
                    logger.info(
                        f"Filtro de fecha post-detalle: {before} → {len(all_posts)} posts"
                    )

        logger.info(f"CityScraper finalizado: {len(all_posts)} posts totales")
        return all_posts

    async def _scrape_city(
        self,
        city: str,
        input: CitySearchInput,
    ) -> list[MarketplacePost]:
        """
        Scraping de una ciudad individual.

        Args:
            city: Nombre de la ciudad (como fue provisto en el input).
            input: Input completo de búsqueda.

        Returns:
            Lista de posts para esta ciudad.
        """
        city_slug = CityNormalizer.to_fb_slug(city)
        normalized_city = CityNormalizer.normalize(city)

        url = self._build_marketplace_url(
            query=input.query,
            days_recent=input.days_recent,
            city_slug=city_slug,
        )

        search_context = {
            "query": input.query,
            "city": city,
            "city_slug": city_slug,
            "normalized_city": normalized_city,
            "days_recent": input.days_recent,
            "max_posts_per_city": input.max_posts_per_city,
        }

        page = await self._new_page()
        try:
            ok = await self._navigate(page, url)
            if not ok:
                logger.warning(f"Navegación fallida para ciudad '{city}'")
                return []

            await self._scroll_to_load_posts(page, input.max_posts_per_city)

            posts = await self._extract_posts_from_page(
                page,
                max_posts=input.max_posts_per_city,
                scraper_type="city",
                search_context=search_context,
            )
        finally:
            await page.close()

        # Sobreescribir normalized_city con la ciudad de búsqueda
        # (más confiable que lo que parsea el location_text del post)
        enriched = []
        for post in posts:
            post = post.model_copy(
                update={
                    "normalized_city": normalized_city,
                    "search_context": search_context,
                }
            )
            enriched.append(post)

        return enriched
