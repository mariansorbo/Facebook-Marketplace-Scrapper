"""Carga del BrowserContext de Playwright (cookies o perfil Edge)."""

from session.manager import SessionManager
from utils.logger import get_logger

logger = get_logger(__name__)


async def load_best_context(manager: SessionManager):
    """
    1. Cookies exportadas (cookies/session.json)
    2. Perfil de Edge (solo si no hay cookies)
    """
    if SessionManager.cookies_exist():
        logger.info("Usando cookies exportadas (cookies/session.json)")
        return await manager.load_context()

    from config.settings import settings

    if settings.edge_user_data_path.exists():
        logger.info("No hay cookies exportadas. Intentando con perfil de Edge...")
        logger.warning("Edge debe estar cerrado para continuar.")
        return await manager.load_context_from_edge_profile()

    raise RuntimeError(
        "No se encontró sesión disponible.\n"
        "Corré: python main.py --import-edge-session"
    )
