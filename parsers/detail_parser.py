"""
DetailParser — Extrae datos de la página individual de un posteo de FB Marketplace.

Qué extrae:
  - description   : texto completo del anuncio (requiere expandir "Ver más" si está truncado)
  - seller_name   : nombre del vendedor
  - location_detail: ubicación precisa (más completa que la de la card)

Estrategia de extracción:
  FB usa nombres de clase generados (cambian con cada deploy). Los atributos
  semánticos como dir="auto", role="button", aria-label, href son mucho más
  estables. Todo el parser se basa en ellos.

  Descripción:
    1. Buscar y clickear "Ver más" / "See more" si existe (expande descripción truncada)
    2. Recolectar todos los span[dir="auto"] con texto significativo (>20 chars)
    3. Excluir: título, precio, textos de navegación, textos muy cortos
    4. El más largo es la descripción (heurística que funciona en >90% de los casos)

  Vendedor:
    Buscar el primer <a> con href que apunte a un perfil de FB (/marketplace/profile/,
    /user/, /people/, o simplemente href que no sea marketplace/item/).
    Tomar su texto como nombre.

  Ubicación:
    Buscar span[dir="auto"] que contenga coma y parezca una ciudad/provincia.
    FB típicamente muestra "Ciudad, Provincia" en el bloque de info del vendedor.
"""

import asyncio
import re
from datetime import datetime
from typing import Optional

from playwright.async_api import Page

from config.settings import settings
from normalizers.date_normalizer import DateNormalizer
from utils.logger import get_logger

logger = get_logger(__name__)

# Botones que expanden la descripción truncada
SEE_MORE_TEXTS = ["Ver más", "See more", "Ver todo", "Más información"]

# Textos que NO son descripción (labels de UI, navegación, etc.)
UI_NOISE_PATTERNS = [
    r"^marketplace$",
    r"^comprar y vender$",
    r"^ver m[aá]s$",
    r"^enviar mensaje$",
    r"^guardar$",
    r"^compartir$",
    r"^denunciar",
    r"^publicado por$",
    r"^detalles del art[ií]culo$",
    r"^descripci[oó]n$",
    r"^ubicaci[oó]n$",
    r"^similar",
    r"^\d+$",           # solo números
    r"^\$[\d\.,]+$",    # solo precio
]

# Patrón para detectar texto de ubicación: "Ciudad, Provincia" o "Ciudad, XX"
LOCATION_RE = re.compile(
    r'^[A-ZÁÉÍÓÚÑ][A-Za-záéíóúñÁÉÍÓÚÑ\s\-]+,\s*[A-Za-záéíóúñÁÉÍÓÚÑ\s]{2,}$'
)


class DetailParser:
    """
    Extrae datos de la página de detalle de un posteo de FB Marketplace.
    Diseñado para reutilizarse en la misma instancia de Page (sin abrir/cerrar por post).
    """

    @classmethod
    async def extract(
        cls,
        page: Page,
        title: str,
        url: str,
        reference_time: datetime | None = None,
    ) -> dict:
        """
        Navega a la URL del posteo y extrae descripción, vendedor y ubicación.

        Args:
            page: Página de Playwright ya inicializada (se reutiliza entre posts).
            title: Título del post (para excluirlo de los candidatos a descripción).
            url: URL del posteo individual.
            reference_time: Momento de referencia para parsear "hace X" (ej. scraped_at de la card).

        Returns:
            Dict con claves: description, seller_name, location_detail,
            listed_text, listed_at_estimated (si hay un bloque tipo "hace 24 semanas").
            Los valores son None si no se pudo extraer.
        """
        result = {
            "description": None,
            "seller_name": None,
            "location_detail": None,
            "listed_text": None,
            "listed_at_estimated": None,
        }

        try:
            await page.goto(url, wait_until="domcontentloaded", timeout=settings.navigation_timeout)
        except Exception as e:
            logger.warning(f"Timeout/error navegando a {url}: {e}")
            return result

        # Verificar que no fuimos redirigidos a login
        if "login" in page.url or "checkpoint" in page.url:
            logger.error("Sesión expirada durante el scraping de detalle.")
            return result

        # Espera mínima para que cargue el contenido dinámico
        await asyncio.sleep(1.5)

        # 1. Expandir descripción truncada
        await cls._click_see_more(page)

        # 2. Extraer datos
        ref = reference_time or datetime.utcnow()
        result["description"] = await cls._extract_description(page, title)
        result["seller_name"] = await cls._extract_seller_name(page)
        result["location_detail"] = await cls._extract_location(page, title)
        listed_text, listed_at = await cls._extract_listed_time(page, ref)
        if listed_text is not None:
            result["listed_text"] = listed_text
        if listed_at is not None:
            result["listed_at_estimated"] = listed_at

        logger.debug(
            f"Detalle extraído — desc: {bool(result['description'])}, "
            f"vendedor: {result['seller_name']}, "
            f"ubicación: {result['location_detail']}, "
            f"antigüedad: {result['listed_text']}"
        )
        return result

    # ──────────────────────────────────────────────────────────
    # Expansión de "Ver más"
    # ──────────────────────────────────────────────────────────

    @classmethod
    async def _click_see_more(cls, page: Page) -> None:
        """
        Busca y clickea el botón "Ver más" para expandir la descripción truncada.
        Si no existe o falla, continúa silenciosamente.
        """
        for text in SEE_MORE_TEXTS:
            try:
                btn = page.get_by_role("button", name=re.compile(text, re.IGNORECASE))
                if await btn.count() > 0:
                    await btn.first.click(timeout=settings.detail_see_more_timeout)
                    await asyncio.sleep(0.6)
                    logger.debug(f"Clicked '{text}' button")
                    return
            except Exception:
                pass

        # Fallback: buscar por texto exacto en cualquier elemento clickeable
        for text in SEE_MORE_TEXTS:
            try:
                el = page.locator(f'[role="button"]:has-text("{text}")')
                if await el.count() > 0:
                    await el.first.click(timeout=settings.detail_see_more_timeout)
                    await asyncio.sleep(0.6)
                    return
            except Exception:
                pass

    # ──────────────────────────────────────────────────────────
    # Descripción
    # ──────────────────────────────────────────────────────────

    @classmethod
    async def _extract_description(cls, page: Page, title: str) -> Optional[str]:
        """
        Extrae la descripción del posteo.

        Estrategia:
        1. Obtener todos los span[dir="auto"] via JS (una sola evaluación, más rápido)
        2. Filtrar ruido (textos de UI, título, precio)
        3. El candidato más largo es la descripción
        """
        try:
            all_texts: list[str] = await page.evaluate("""
                () => Array.from(document.querySelectorAll('span[dir="auto"]'))
                          .map(el => el.innerText.trim())
                          .filter(t => t.length > 0)
            """)
        except Exception as e:
            logger.debug(f"Error evaluando JS para descripción: {e}")
            return None

        title_norm = (title or "").strip().lower()
        candidates = []

        for text in all_texts:
            text = text.strip()
            if not text or len(text) < 15:
                continue
            if text.lower() == title_norm:
                continue
            if cls._is_ui_noise(text):
                continue
            candidates.append(text)

        if not candidates:
            return None

        # El más largo es el más probable de ser la descripción real
        best = max(candidates, key=len)

        # Limpiar saltos de línea múltiples
        best = re.sub(r'\n{3,}', '\n\n', best).strip()
        return best

    @staticmethod
    def _is_ui_noise(text: str) -> bool:
        """Determina si un texto es ruido de la interfaz de FB (no descripción real)."""
        lower = text.lower().strip()
        for pattern in UI_NOISE_PATTERNS:
            if re.match(pattern, lower):
                return True
        # Textos muy cortos con palabras sueltas → probablemente labels
        if len(text) < 25 and len(text.split()) <= 3:
            return True
        return False

    # ──────────────────────────────────────────────────────────
    # Vendedor
    # ──────────────────────────────────────────────────────────

    @classmethod
    async def _extract_seller_name(cls, page: Page) -> Optional[str]:
        """
        Extrae el nombre del vendedor desde la página de detalle.

        FB Marketplace muestra el vendedor en un <a> que apunta a su perfil.
        Los perfiles pueden estar en /marketplace/profile/, /user/, /people/ o /<username>/
        """
        try:
            # Evaluar JS para encontrar el enlace de perfil de vendedor
            name = await page.evaluate("""
                () => {
                    // Patrones de URLs de perfil de FB
                    const profilePatterns = [
                        '/marketplace/profile/',
                        '/user/',
                        '/people/',
                    ];

                    const anchors = Array.from(document.querySelectorAll('a[href]'));

                    for (const pattern of profilePatterns) {
                        const match = anchors.find(a =>
                            a.href.includes(pattern) &&
                            a.innerText.trim().length > 1 &&
                            a.innerText.trim().length < 80
                        );
                        if (match) return match.innerText.trim();
                    }

                    // Fallback: buscar en el bloque de info del vendedor cualquier
                    // <a> que no apunte a marketplace/item/ y tenga texto con nombre
                    const nonMarketplace = anchors.find(a =>
                        !a.href.includes('/marketplace/item/') &&
                        !a.href.includes('/marketplace/search') &&
                        !a.href.includes('facebook.com/marketplace') &&
                        a.href.startsWith('https://www.facebook.com/') &&
                        a.innerText.trim().length > 2 &&
                        a.innerText.trim().length < 80 &&
                        !/^(marketplace|comprar|buscar|inicio)/i.test(a.innerText.trim())
                    );
                    return nonMarketplace ? nonMarketplace.innerText.trim() : null;
                }
            """)
            return name if name else None
        except Exception as e:
            logger.debug(f"Error extrayendo vendedor: {e}")
            return None

    # ──────────────────────────────────────────────────────────
    # Ubicación
    # ──────────────────────────────────────────────────────────

    @classmethod
    async def _extract_location(cls, page: Page, title: str) -> Optional[str]:
        """
        Extrae la ubicación precisa del vendedor desde la página de detalle.

        FB Marketplace muestra la ubicación en formato "Ciudad, Provincia"
        cerca del bloque de info del vendedor. Se busca el primer texto
        que coincida con ese patrón.
        """
        try:
            all_texts: list[str] = await page.evaluate("""
                () => Array.from(document.querySelectorAll('span[dir="auto"], span'))
                          .map(el => el.innerText.trim())
                          .filter(t => t.length > 3 && t.length < 80)
            """)
        except Exception as e:
            logger.debug(f"Error evaluando JS para ubicación: {e}")
            return None

        title_lower = (title or "").strip().lower()

        for text in all_texts:
            text = text.strip()
            if not text or text.lower() == title_lower:
                continue
            # Debe tener una coma (Ciudad, Provincia) y ajustarse al patrón
            if "," in text and LOCATION_RE.match(text):
                return text

        return None

    # ──────────────────────────────────────────────────────────
    # Antigüedad ("hace 24 semanas", etc.)
    # ──────────────────────────────────────────────────────────

    @classmethod
    async def _extract_listed_time(
        cls, page: Page, reference_time: datetime
    ) -> tuple[Optional[str], Optional[datetime]]:
        """
        Busca en spans un texto relativo con "hace" (ej. <span>hace 24 semanas</span>).
        Si hay varios candidatos, se prioriza el texto más corto (suele ser la etiqueta de tiempo).
        """
        try:
            all_texts: list[str] = await page.evaluate("""
                () => {
                    const out = [];
                    const seen = new Set();
                    for (const el of document.querySelectorAll('span[dir="auto"], span')) {
                        const t = el.innerText.trim();
                        if (!t || t.length > 120 || !/hace\\s+\\d+/i.test(t)) continue;
                        if (seen.has(t)) continue;
                        seen.add(t);
                        out.push(t);
                    }
                    return out;
                }
            """)
        except Exception as e:
            logger.debug(f"Error evaluando spans de antigüedad: {e}")
            return None, None

        candidates: list[tuple[int, str, datetime]] = []
        for text in all_texts:
            parsed = DateNormalizer.parse(text, reference_time=reference_time)
            if parsed is None:
                continue
            listed = DateNormalizer.extract_listed_text(text) or text.strip()
            candidates.append((len(text), listed, parsed))

        if not candidates:
            return None, None

        candidates.sort(key=lambda x: x[0])
        _, listed_text, listed_at = candidates[0]
        return listed_text, listed_at
