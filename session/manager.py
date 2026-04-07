import json
from pathlib import Path
from typing import Any, Optional

from playwright.async_api import BrowserContext, Page, async_playwright

from config.settings import settings
from utils.logger import get_logger

logger = get_logger(__name__)

FB_LOGIN_URL = "https://www.facebook.com/login"
FB_MARKETPLACE_URL = "https://www.facebook.com/marketplace"
SESSION_CHECK_URL = "https://www.facebook.com/marketplace"


class SessionManager:
    """
    Gestiona la sesión de Facebook Marketplace.

    Tres modos disponibles (en orden de preferencia):

    1. EDGE PROFILE (recomendado):
       Playwright levanta Edge con el perfil real del usuario (donde FB ya está logueado).
       Requiere que Edge esté cerrado al momento de correr el scraper.
       → load_context_from_edge_profile()

    2. COOKIES EXPORTADAS (fallback flexible):
       Exporta las cookies de FB desde Edge y las guarda en cookies/session.json.
       Luego el scraper corre con Chromium en headless sin necesitar Edge abierto.
       → import_edge_session()   (exportación)
       → load_context()          (uso posterior)

    3. LOGIN MANUAL (último recurso):
       Abre Chromium, el usuario logea a mano, se guardan las cookies.
       → login_and_save()

    NUNCA se guardan credenciales (usuario/contraseña). Solo cookies.
    """

    def __init__(self, playwright_instance=None):
        self.playwright = playwright_instance
        self.browser = None
        self.context: Optional[BrowserContext] = None

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        await self.close()

    async def close(self):
        if self.context:
            try:
                await self.context.close()
            except Exception:
                pass
        if self.browser:
            try:
                await self.browser.close()
            except Exception:
                pass

    @staticmethod
    def _edge_persistent_launch_kwargs(
        user_data_dir: Path,
        *,
        headless: bool,
    ) -> dict[str, Any]:
        """
        Opciones comunes para launch_persistent_context con Edge en Windows.
        Requiere que NO haya otra instancia de Edge usando el mismo User Data.
        """
        prof = (settings.edge_profile_directory or "Default").strip()
        return {
            "user_data_dir": str(user_data_dir),
            "channel": "msedge",
            "headless": headless,
            "args": [
                f"--profile-directory={prof}",
                "--disable-blink-features=AutomationControlled",
                "--no-sandbox",
                "--disable-dev-shm-usage",
            ],
            # Evita que Edge cierre al instante en algunos equipos/políticas
            "ignore_default_args": ["--enable-automation"],
            "viewport": {
                "width": settings.viewport_width,
                "height": settings.viewport_height,
            },
            "locale": "es-AR",
            "timezone_id": "America/Argentina/Buenos_Aires",
        }

    @staticmethod
    def _warn_if_edge_profile_locked(user_data_dir: Path) -> None:
        lock = user_data_dir / "SingletonLock"
        if lock.exists():
            logger.warning(
                "Existe SingletonLock en el perfil de Edge: suele indicar que Edge u otro "
                "proceso (p. ej. msedgewebview2) sigue usando el perfil. "
                "Cerrá todas las ventanas y en el Administrador de tareas finalizá "
                "'Microsoft Edge' y procesos 'WebView2'."
            )

    # ──────────────────────────────────────────────────────────
    # MODO 1 — Edge Profile
    # ──────────────────────────────────────────────────────────

    async def load_context_from_edge_profile(
        self,
        profile_path: Path | None = None,
        headless: bool = False,
    ) -> BrowserContext:
        """
        Levanta Edge con el perfil real del usuario usando launch_persistent_context.
        La sesión de FB ya está activa dentro del perfil → no requiere login.

        IMPORTANTE: Edge debe estar completamente cerrado antes de llamar a esto.
        Si Edge está abierto, Playwright no puede bloquear el perfil y lanzará error.

        Args:
            profile_path: Ruta al User Data de Edge. Default: perfil del Administrador.
            headless: Correr en modo headless (no recomendado para anti-detección).

        Returns:
            BrowserContext listo para usar con la sesión de FB activa.
        """
        user_data_dir = profile_path or settings.edge_user_data_path

        if not user_data_dir.exists():
            raise RuntimeError(
                f"No se encontró el perfil de Edge en: {user_data_dir}\n"
                "Verificá la ruta o usá otro modo de sesión."
            )

        logger.info(f"Cargando perfil de Edge desde: {user_data_dir}")
        logger.info("IMPORTANTE: Edge debe estar cerrado para continuar.")
        self._warn_if_edge_profile_locked(user_data_dir)

        kw = self._edge_persistent_launch_kwargs(user_data_dir, headless=headless)
        self.context = await self.playwright.chromium.launch_persistent_context(**kw)
        self.context.set_default_timeout(settings.navigation_timeout)

        logger.info("Contexto de Edge cargado exitosamente.")
        return self.context

    # ──────────────────────────────────────────────────────────
    # MODO 2 — Exportar cookies desde Edge
    # ──────────────────────────────────────────────────────────

    async def import_edge_session(
        self,
        profile_path: Path | None = None,
    ) -> None:
        """
        Abre Edge con el perfil real, navega a FB Marketplace, extrae las cookies
        de la sesión activa y las guarda en cookies/session.json.

        Después de esto, load_context() puede usarse sin necesitar Edge ni el perfil.

        IMPORTANTE: Edge y procesos WebView2 deben estar **cerrados**; si no, el perfil
        queda bloqueado (SingletonLock) y el navegador se cierra al instante.

        Uso: python main.py --import-edge-session
        """
        user_data_dir = profile_path or settings.edge_user_data_path

        logger.info("Importando sesión desde perfil de Edge...")
        logger.info(
            "Cerrá Edge por completo (y apps que usen WebView2). "
            "Si falla, probá en PowerShell: Get-Process msedge* | Stop-Process -Force"
        )
        self._warn_if_edge_profile_locked(user_data_dir)

        async with async_playwright() as p:
            try:
                kw = self._edge_persistent_launch_kwargs(user_data_dir, headless=False)
                context = await p.chromium.launch_persistent_context(**kw)
            except Exception as e:
                raise RuntimeError(
                    f"No se pudo abrir Edge con el perfil: {e}\n\n"
                    "Comprobaciones:\n"
                    "  • Task Manager → finalizar todos los 'Microsoft Edge' y 'WebView2'.\n"
                    "  • Si usás otro perfil (no Default), en .env: EDGE_PROFILE_DIRECTORY=Profile 1\n"
                    "  • Alternativa sin Edge:  python main.py --login\n"
                ) from e

            page = await context.new_page()

            logger.info("Navegando a Facebook Marketplace...")
            await page.goto(FB_MARKETPLACE_URL, wait_until="domcontentloaded")
            await page.wait_for_timeout(3000)

            current_url = page.url
            if "login" in current_url or "checkpoint" in current_url:
                await context.close()
                raise RuntimeError(
                    "FB no detectó sesión activa en el perfil de Edge. "
                    "Asegurate de estar logueado en FB dentro de Edge."
                )

            # Extraer y guardar cookies de FB
            fb_cookies = await context.cookies("https://www.facebook.com")
            await self._save_cookies_list(fb_cookies)

            logger.info(
                f"Sesión importada exitosamente: {len(fb_cookies)} cookies de FB guardadas."
            )
            await context.close()

    # ──────────────────────────────────────────────────────────
    # MODO 3 — Login manual
    # ──────────────────────────────────────────────────────────

    async def login_and_save(self) -> None:
        """
        Abre Chromium para que el usuario logee manualmente en FB.
        Guarda las cookies al terminar.

        Uso: python main.py --login
        """
        logger.info("Iniciando flujo de login manual...")
        logger.info("Se abrirá el browser. Logueate en Facebook y navegá a Marketplace.")

        async with async_playwright() as p:
            browser = await p.chromium.launch(
                headless=False,
                args=["--disable-blink-features=AutomationControlled"],
            )
            context = await browser.new_context(
                viewport={"width": settings.viewport_width, "height": settings.viewport_height},
                user_agent=settings.user_agent,
                locale="es-AR",
                timezone_id="America/Argentina/Buenos_Aires",
            )
            page = await context.new_page()
            await page.goto(FB_LOGIN_URL)
            logger.info(f"Browser abierto en: {FB_LOGIN_URL}")

            input("\n>>> Logueate en Facebook y luego presioná Enter acá...\n")

            await page.goto(FB_MARKETPLACE_URL)
            await page.wait_for_timeout(2000)

            cookies = await context.cookies()
            await self._save_cookies_list(cookies)
            logger.info("Login exitoso. Cookies guardadas.")
            await browser.close()

    # ──────────────────────────────────────────────────────────
    # Carga de contexto con cookies exportadas
    # ──────────────────────────────────────────────────────────

    async def load_context(self) -> BrowserContext:
        """
        Crea un BrowserContext de Chromium con las cookies exportadas previamente.
        Funciona tanto con cookies de --import-edge-session como de --login.

        Raises:
            RuntimeError: Si no hay cookies guardadas en disco.
        """
        if not self.cookies_exist():
            raise RuntimeError(
                "No hay cookies de sesión guardadas.\n"
                "Opciones:\n"
                "  python main.py --import-edge-session   (usa tu sesión de Edge)\n"
                "  python main.py --login                  (login manual)"
            )

        self.browser = await self.playwright.chromium.launch(
            headless=settings.headless,
            args=[
                "--disable-blink-features=AutomationControlled",
                "--no-sandbox",
                "--disable-dev-shm-usage",
            ],
        )
        self.context = await self.browser.new_context(
            viewport={"width": settings.viewport_width, "height": settings.viewport_height},
            user_agent=settings.user_agent,
            locale="es-AR",
            timezone_id="America/Argentina/Buenos_Aires",
        )
        self.context.set_default_timeout(settings.navigation_timeout)

        cookies = self._load_cookies_from_disk()
        await self.context.add_cookies(cookies)
        logger.info(f"Sesión cargada con {len(cookies)} cookies (modo Chromium headless)")

        return self.context

    # ──────────────────────────────────────────────────────────
    # Verificación y refresco
    # ──────────────────────────────────────────────────────────

    async def verify_session(self, context: BrowserContext) -> bool:
        """
        Navega a Marketplace y verifica que la sesión siga activa.

        Returns:
            True si está logueado, False si FB redirigió a login.
        """
        page = await context.new_page()
        try:
            await page.goto(SESSION_CHECK_URL, wait_until="domcontentloaded")
            current_url = page.url

            if "login" in current_url or "checkpoint" in current_url:
                logger.warning("Sesión expirada o bloqueada. Necesitás renovarla.")
                return False

            logger.info("Sesión activa verificada.")
            return True
        except Exception as e:
            logger.error(f"Error verificando sesión: {e}")
            return False
        finally:
            await page.close()

    async def refresh_cookies(self, context: BrowserContext) -> None:
        """Persiste las cookies actuales del contexto (mantiene sesión fresca)."""
        cookies = await context.cookies()
        await self._save_cookies_list(cookies)
        logger.debug(f"Cookies actualizadas en disco ({len(cookies)} cookies)")

    # ──────────────────────────────────────────────────────────
    # Helpers internos
    # ──────────────────────────────────────────────────────────

    @staticmethod
    def cookies_exist() -> bool:
        path = settings.cookies_path
        return path.exists() and path.stat().st_size > 10

    @staticmethod
    def _load_cookies_from_disk() -> list[dict]:
        path = settings.cookies_path
        if not path.exists():
            return []
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except (json.JSONDecodeError, IOError) as e:
            logger.error(f"Error leyendo cookies desde {path}: {e}")
            return []

    @staticmethod
    async def _save_cookies_list(cookies: list[dict]) -> None:
        path = settings.cookies_path
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(cookies, f, indent=2)
        logger.info(f"Cookies guardadas en {path} ({len(cookies)} cookies)")
