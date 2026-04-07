from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Rutas
    cookies_path: Path = BASE_DIR / "cookies" / "session.json"
    data_path: Path = BASE_DIR / "data"
    logs_path: Path = BASE_DIR / "logs"

    # ⚠️  RUTA DE EDGE — DEPENDE DEL USUARIO/MÁQUINA
    # Esta ruta apunta al perfil de Edge donde tenés FB logueado.
    # El default es válido para Windows con usuario "Administrator".
    # Si cambiás de máquina o usuario, sobreescribí en .env:
    #   EDGE_USER_DATA_PATH=C:\Users\TuUsuario\AppData\Local\Microsoft\Edge\User Data
    edge_user_data_path: Path = Path(
        r"C:\Users\Administrator\AppData\Local\Microsoft\Edge\User Data"
    )
    # Carpeta de perfil dentro de "User Data" (Default, Profile 1, etc.)
    # Sobreescribir en .env si usás un perfil distinto: EDGE_PROFILE_DIRECTORY=Profile 1
    edge_profile_directory: str = Field(default="Default", description="Nombre del perfil de Edge")

    # Playwright
    headless: bool = False
    navigation_timeout: int = 30_000   # ms
    selector_timeout: int = 15_000     # ms
    min_delay: float = 1.5             # segundos
    max_delay: float = 3.5             # segundos
    inter_city_delay: float = 3.0      # segundos entre ciudades

    # Browser
    user_agent: str = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    )
    viewport_width: int = 1280
    viewport_height: int = 900

    # Facebook Marketplace
    fb_base_url: str = "https://www.facebook.com"
    fb_marketplace_url: str = "https://www.facebook.com/marketplace"

    # Geocoding (Nominatim)
    nominatim_user_agent: str = "fb_marketplace_scrapper/1.0"
    geocode_timeout: int = 10          # segundos
    geocode_cache_enabled: bool = True

    # Logging
    log_level: str = "INFO"

    # Scraping
    scroll_pause: float = 1.8          # segundos entre scrolls
    max_scroll_attempts: int = 25      # límite de scrolls por página
    items_per_scroll: int = 8          # estimado de nuevos items por scroll

    # Detail scraping
    detail_page_delay_min: float = 2.0  # delay mínimo entre páginas de detalle
    detail_page_delay_max: float = 4.0  # delay máximo entre páginas de detalle
    detail_see_more_timeout: int = 2000  # ms para esperar el botón "Ver más"

    # Tabla preview en consola (main.py — Rich). Sobrescribir vía .env, ej. PREVIEW_COL_TITLE=40
    preview_col_num: int = Field(default=3, ge=1, le=120)
    preview_col_price: int = Field(default=9, ge=4, le=120)
    preview_col_title: int = Field(default=30, ge=8, le=200)
    preview_col_url: int = Field(
        default=3,
        ge=3,
        le=12,
        description="Ancho fijo columna URL (celda muestra el texto «URL»; el enlace es la URL real)",
    )
    preview_col_listed: int = Field(default=11, ge=6, le=120)
    preview_col_location: int = Field(default=12, ge=8, le=200)
    preview_col_description_ratio: int = Field(
        default=2,
        ge=1,
        le=20,
        description="Ratio Rich para la columna DESCRIPCION (más alto = más ancho relativo)",
    )


settings = Settings()
