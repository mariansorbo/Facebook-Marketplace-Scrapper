import asyncio
import random
from datetime import datetime
from typing import Optional

from playwright.async_api import BrowserContext, Page
from playwright_stealth import stealth_async

from config.settings import settings
from models.post import MarketplacePost
from parsers.post_parser import PostParser
from normalizers.city_normalizer import CityNormalizer
from normalizers.date_normalizer import DateNormalizer
from utils.logger import get_logger
from utils.text import TextUtils

logger = get_logger(__name__)


class BaseScraper:
    """
    Clase base con toda la lógica de navegación, scroll y extracción de cards.

    Responsabilidades:
    - Abrir/cerrar páginas en el BrowserContext provisto
    - Navegar a URLs de Marketplace
    - Scroll infinito hasta alcanzar max_posts o fin de página
    - Extraer raw posts de la página
    - Convertir raw posts a MarketplacePost
    - Delays anti-detección

    NO gestiona sesión ni cookies (eso es SessionManager).
    NO aplica filtros de fecha/ubicación (eso es cada scraper hijo).
    """

    def __init__(self, context: BrowserContext):
        self.context = context
        self._scraped_at: datetime = datetime.utcnow()

    async def _new_page(self) -> Page:
        """Crea una nueva página con stealth aplicado."""
        page = await self.context.new_page()
        await stealth_async(page)
        page.set_default_timeout(settings.navigation_timeout)
        return page

    async def _navigate(self, page: Page, url: str) -> bool:
        """
        Navega a una URL y espera a que cargue el contenido principal.

        Returns:
            True si la navegación fue exitosa, False si hubo error.
        """
        try:
            logger.info(f"Navegando a: {url}")
            response = await page.goto(url, wait_until="domcontentloaded")

            current_url = page.url
            if "login" in current_url or "checkpoint" in current_url:
                logger.error("FB redirigió a login. Sesión expirada o bloqueada.")
                return False

            # Pausa inicial para que cargue el contenido dinámico
            await self._random_delay(1.5, 3.0)
            return True

        except Exception as e:
            logger.error(f"Error navegando a {url}: {e}")
            return False

    async def _scroll_to_load_posts(self, page: Page, max_posts: int) -> None:
        """
        Scroll infinito para cargar más posts hasta alcanzar max_posts
        o agotar el contenido de la página.

        Estrategia:
        1. Contar posts visibles actuales
        2. Scrollear hacia abajo
        3. Esperar a que carguen nuevos posts
        4. Repetir hasta max_posts o max_scroll_attempts sin nuevos posts
        """
        last_count = 0
        stalled_scrolls = 0
        max_stalled = 4  # Si 4 scrolls consecutivos no traen posts nuevos → parar

        for attempt in range(settings.max_scroll_attempts):
            current_count = await page.locator('a[href*="/marketplace/item/"]').count()

            if current_count >= max_posts:
                logger.debug(f"Alcanzado max_posts={max_posts} (actuales: {current_count})")
                break

            if current_count > last_count:
                stalled_scrolls = 0
                logger.debug(f"Scroll {attempt+1}: {last_count} → {current_count} posts")
            else:
                stalled_scrolls += 1
                if stalled_scrolls >= max_stalled:
                    logger.debug(f"Sin nuevos posts en {max_stalled} scrolls consecutivos. Deteniendo.")
                    break

            last_count = current_count

            # Scroll suave hasta el final
            await page.evaluate(
                "window.scrollTo({ top: document.body.scrollHeight, behavior: 'smooth' })"
            )
            await self._random_delay(settings.scroll_pause, settings.scroll_pause + 1.0)

    async def _extract_posts_from_page(
        self,
        page: Page,
        max_posts: int,
        scraper_type: str,
        search_context: dict,
    ) -> list[MarketplacePost]:
        """
        Extrae y convierte todos los posts de la página actual.

        Args:
            page: Página de Playwright con los resultados cargados.
            max_posts: Límite máximo de posts a retornar.
            scraper_type: "range" o "city".
            search_context: Dict con los parámetros de búsqueda originales.

        Returns:
            Lista de MarketplacePost (sin filtros de fecha/ubicación).
        """
        self._scraped_at = datetime.utcnow()
        raw_posts = await PostParser.extract_raw_posts_from_page(page, self._scraped_at)

        logger.info(f"Posts raw extraídos: {len(raw_posts)}")

        posts = []
        for raw in raw_posts[:max_posts]:
            post = self._build_post(raw, scraper_type, search_context)
            posts.append(post)

        return posts

    async def enrich_sequential(
        self,
        posts: list[MarketplacePost],
        show_progress: bool = True,
    ) -> tuple[list[MarketplacePost], float]:
        """
        Enriquece posts de forma SECUENCIAL: una pestaña, un post a la vez.
        Más lento pero menor riesgo de detección.

        Returns:
            (posts_enriquecidos, segundos_transcurridos)
        """
        from scrapers.detail_enricher import enrich_sequential
        result = await enrich_sequential(self.context, posts, show_progress)
        result.print_summary()
        return result.posts, result.elapsed_s

    async def enrich_parallel(
        self,
        posts: list[MarketplacePost],
        max_concurrent: int = 4,
        show_progress: bool = True,
    ) -> tuple[list[MarketplacePost], float]:
        """
        Enriquece posts en PARALELO: hasta `max_concurrent` pestañas simultáneas.
        Mucho más rápido. Cada pestaña maneja un post independiente.

        Args:
            max_concurrent: Pestañas simultáneas (recomendado: 3-5).

        Returns:
            (posts_enriquecidos, segundos_transcurridos)
        """
        from scrapers.detail_enricher import enrich_parallel
        result = await enrich_parallel(self.context, posts, max_concurrent, show_progress)
        result.print_summary()
        return result.posts, result.elapsed_s

    def _build_post(
        self,
        raw: dict,
        scraper_type: str,
        search_context: dict,
    ) -> MarketplacePost:
        """Convierte un dict raw a un MarketplacePost estructurado."""
        location_text = raw.get("location_text")
        city_text = raw.get("city_text") or (
            location_text.split("·")[0].strip() if location_text else None
        )

        normalized_city = CityNormalizer.normalize(city_text) if city_text else None

        listed_text = raw.get("listed_text")
        listed_at_estimated = DateNormalizer.parse(
            listed_text,
            reference_time=raw.get("scraped_at", self._scraped_at),
        )

        return MarketplacePost(
            post_id=raw["post_id"],
            url=raw["url"],
            title=raw.get("title", ""),
            price=raw.get("price"),
            price_numeric=raw.get("price_numeric"),
            location_text=location_text,
            normalized_city=normalized_city,
            listed_text=listed_text,
            listed_at_estimated=listed_at_estimated,
            image=raw.get("image"),
            seller_name=raw.get("seller_name"),
            description=None,  # v2: requiere entrar al detalle del post
            scraped_at=raw.get("scraped_at", self._scraped_at),
            scraper_type=scraper_type,
            search_context=search_context,
        )

    @staticmethod
    async def _random_delay(min_s: float | None = None, max_s: float | None = None) -> None:
        """Pausa aleatoria entre acciones para simular comportamiento humano."""
        min_s = min_s if min_s is not None else settings.min_delay
        max_s = max_s if max_s is not None else settings.max_delay
        delay = random.uniform(min_s, max_s)
        await asyncio.sleep(delay)

    @staticmethod
    def _build_marketplace_url(
        query: str,
        latitude: float | None = None,
        longitude: float | None = None,
        radius_km: int | None = None,
        days_recent: int | None = None,
        city_slug: str | None = None,
    ) -> str:
        """
        Construye la URL de búsqueda de Facebook Marketplace.

        Para range scraper: usa latitude/longitude/radius.
        Para city scraper: usa el slug de ciudad en la ruta.
        """
        import urllib.parse

        params: dict[str, str] = {
            "query": query,
            "exact": "false",
        }

        if latitude is not None and longitude is not None:
            params["latitude"] = str(round(latitude, 6))
            params["longitude"] = str(round(longitude, 6))

        if radius_km is not None:
            params["radius"] = str(radius_km)

        if days_recent is not None:
            # FB usa daysSinceListed en la UI actual (p.ej. .../search?daysSinceListed=1&query=...)
            params["daysSinceListed"] = str(days_recent)

        query_string = urllib.parse.urlencode(params)

        if city_slug:
            base = f"https://www.facebook.com/marketplace/{city_slug}/search"
        else:
            base = "https://www.facebook.com/marketplace/search"

        return f"{base}?{query_string}"
