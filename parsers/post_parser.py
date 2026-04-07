import re
from datetime import datetime
from typing import Optional

from playwright.async_api import Page, ElementHandle

from utils.logger import get_logger
from utils.text import TextUtils
from parsers.location_parser import LocationParser

logger = get_logger(__name__)

LISTING_LINK_SELECTOR = 'a[href*="/marketplace/item/"]'

# ──────────────────────────────────────────────────────────────
# Patrones de extracción para texto de cards
# ──────────────────────────────────────────────────────────────

# Precio al inicio: "$45.000" o "$ 45.000" o "$45.000 $50.000" (doble precio con tachado)
PRICE_AT_START_RE = re.compile(
    r'^(\$\s*[\d][\d\.,\s]*(?:\$\s*[\d][\d\.,\s]*)?)',
)

# Ubicación al final de un string: "Villa Domínico, BA" / "Lanús Oeste, BA" / "CABA"
# Cubre abreviaturas de provincias argentinas (2-4 chars mayúscula)
# y nombres de ciudad de 1-4 palabras con posibles tildes
LOCATION_AT_END_RE = re.compile(
    r'([A-ZÁÉÍÓÚÑ][\wÁÉÍÓÚÑáéíóúñ]+(?:\s+[\wÁÉÍÓÚÑáéíóúñ]+){0,3}'
    r'(?:,\s*[A-Z]{2,4})?)$'
)

# Palabras clave de tiempo (para detectar líneas de ubicación+tiempo)
TIME_KEYWORDS = ("hace", "ayer", "hoy", "·", "•", "recién", "recien")

# Prefijos que indican que una línea es el precio
PRICE_LINE_RE = re.compile(
    r'^[\$\€\£]|^[Aa]\s*consultar|^gratis$|^free$|^precio\s',
    re.IGNORECASE,
)


class PostParser:
    """
    Parsea los elementos HTML de las cards de FB Marketplace.

    Problema real observado en producción:
    FB Marketplace renderiza las cards con el texto en una sola línea:
      "$100.000 Valeton Dapper Mini Pedal de efectos Villa Domínico, BA"

    En lugar de las 3 líneas esperadas (precio / título / ubicación).

    Solución:
    1. Preservar los \\n del inner_text (NO colapsar con TextUtils.clean antes de parsear)
    2. Si hay múltiples líneas → parseo por líneas
    3. Si hay una sola línea → extracción por regex:
       a. Precio desde el inicio
       b. Ubicación desde el final (patrón "Ciudad, PROV")
       c. Título = lo que queda en el medio
    """

    @classmethod
    async def extract_raw_posts_from_page(
        cls,
        page: Page,
        scraped_at: datetime | None = None,
    ) -> list[dict]:
        if scraped_at is None:
            scraped_at = datetime.utcnow()

        try:
            await page.wait_for_selector(LISTING_LINK_SELECTOR, timeout=15_000)
        except Exception:
            logger.warning("No se encontraron listings en la página.")
            return []

        elements = await page.query_selector_all(LISTING_LINK_SELECTOR)
        logger.debug(f"Encontrados {len(elements)} elementos de listing en la página")

        posts = []
        seen_ids: set[str] = set()

        for element in elements:
            try:
                raw = await cls._parse_card_element(element, scraped_at)
                if raw and raw.get("post_id") and raw["post_id"] not in seen_ids:
                    seen_ids.add(raw["post_id"])
                    posts.append(raw)
            except Exception as e:
                logger.debug(f"Error parseando card: {e}")
                continue

        return posts

    @classmethod
    async def _parse_card_element(
        cls,
        element: ElementHandle,
        scraped_at: datetime,
    ) -> dict | None:
        href = await element.get_attribute("href")
        if not href:
            return None

        url = TextUtils.build_absolute_url(href)
        post_id = TextUtils.extract_post_id_from_url(url)
        if not post_id:
            return None

        try:
            # IMPORTANTE: usar clean() que preserva \n, NO clean_inline()
            inner_text = await element.inner_text()
            inner_text = TextUtils.clean(inner_text)
        except Exception:
            inner_text = ""

        image_src = await cls._extract_image(element)
        parsed = cls._parse_card_text(inner_text)

        price_raw = parsed.get("price")
        return {
            "post_id": post_id,
            "url": url,
            "title": parsed.get("title", ""),
            "price": price_raw,
            "price_numeric": TextUtils.extract_price_numeric(price_raw or ""),
            "location_text": parsed.get("location_text"),
            "city_text": parsed.get("city_text"),
            "listed_text": parsed.get("listed_text"),
            "image": image_src,
            "scraped_at": scraped_at,
        }

    @staticmethod
    async def _extract_image(element: ElementHandle) -> Optional[str]:
        try:
            img = await element.query_selector("img")
            if img:
                return await img.get_attribute("src")
        except Exception:
            pass
        return None

    @classmethod
    def _parse_card_text(cls, text: str) -> dict:
        """
        Entrada: texto raw de la card (puede tener \\n o ser una sola línea).

        Casos reales observados:
          Multi-línea (ideal):
            "$45.000\\nNotebook Lenovo\\nLanús · hace 2 horas"

          Una sola línea (frecuente en FB):
            "$100.000 Valeton Dapper Mini Pedal de efectos Villa Domínico, BA"
            "$38.000 $40.000 Pedal de distorsion Dock Sud, BA"
            "A consultar Guitarra eléctrica CABA"
        """
        if not text:
            return {}

        lines = [l for l in text.split("\n") if l.strip()]

        if len(lines) >= 2:
            return cls._parse_multiline(lines)
        elif len(lines) == 1:
            return cls._parse_single_line(lines[0])
        return {}

    @classmethod
    def _parse_multiline(cls, lines: list[str]) -> dict:
        """Parseo cuando hay 2+ líneas separadas por \\n."""
        price_line = None
        title_line = None
        location_time_line = None

        for line in lines:
            lower = line.lower()

            if price_line is None and PRICE_LINE_RE.match(line):
                price_line = line
                continue

            if location_time_line is None and any(kw in lower for kw in TIME_KEYWORDS):
                location_time_line = line
                continue

            if title_line is None:
                title_line = line

        # Fallback: si no encontramos título, usar la primera línea no-precio
        if title_line is None:
            for line in lines:
                if line != price_line and line != location_time_line:
                    title_line = line
                    break

        return cls._build_result(price_line, title_line, location_time_line)

    @classmethod
    def _parse_single_line(cls, text: str) -> dict:
        """
        Parseo cuando todo viene en una sola línea.

        Estrategia:
        1. Extraer precio desde el inicio con regex
        2. Extraer ubicación desde el final con regex (patrón "Ciudad, PROV")
        3. El resto del medio es el título
        """
        remaining = text.strip()
        price_raw = None
        location_text = None
        title = None

        # 1. Extraer precio del inicio
        price_match = PRICE_AT_START_RE.match(remaining)
        if price_match:
            price_raw = price_match.group(1).strip()
            remaining = remaining[price_match.end():].strip()
        elif re.match(r'^[Aa]\s*consultar|^gratis', remaining, re.IGNORECASE):
            # Precio textual
            price_end = re.match(r'^([Aa]\s*consultar|gratis)\s*', remaining, re.IGNORECASE)
            if price_end:
                price_raw = price_end.group(1)
                remaining = remaining[price_end.end():].strip()

        # 2. Extraer ubicación del final
        # Buscar patrón: "Palabras Ciudad, PROV" al final
        # Provincia argentina: 2-4 letras mayúsculas (BA, CABA, Cba, SF, etc.)
        loc_match = re.search(
            r'\s([A-ZÁÉÍÓÚÑ][\wÁÉÍÓÚÑáéíóúñ]+(?:\s+[\wÁÉÍÓÚÑáéíóúñ]+){0,3}'
            r'(?:,\s*[A-Z]{2,5})?)$',
            remaining,
        )
        if loc_match:
            location_text = loc_match.group(1).strip()
            title = remaining[:loc_match.start()].strip()
        else:
            # Sin ubicación detectable → todo es título
            title = remaining

        # 3. Limpiar título (quitar basura residual)
        if title:
            title = TextUtils.clean_inline(title)

        return cls._build_result(price_raw, title or "", location_text)

    @staticmethod
    def _build_result(
        price: Optional[str],
        title: Optional[str],
        location_time_text: Optional[str],
    ) -> dict:
        """Construye el dict de resultado y extrae ciudad/tiempo de location_time_text."""
        city_text = None
        listed_text = None
        location_text = location_time_text

        if location_time_text:
            city_text = LocationParser.extract_city(location_time_text)
            listed_text = LocationParser.extract_time(location_time_text)

            # Si la ubicación solo tiene ciudad (sin tiempo), ciudad = todo el texto
            if not city_text and not listed_text:
                city_text = location_time_text

        return {
            "price": price,
            "title": title or "",
            "location_text": location_text,
            "city_text": city_text,
            "listed_text": listed_text,
        }
