# Facebook Marketplace Scrapper

Sistema de scraping de Facebook Marketplace con dos modos: por rango geográfico y por ciudades específicas.

## Stack

- Python 3.11+
- Playwright (async) + playwright-stealth — automatización de browser
- Pydantic v2 — validación de inputs y modelos de datos
- Geopy / Nominatim — geocoding y cálculo de distancias
- Unidecode — normalización de texto

## Comandos esenciales

```bash
# Instalar dependencias (primera vez)
pip install -r requirements.txt
playwright install msedge

# Importar sesión desde Edge (reemplaza el login manual)
python main.py --import-edge-session

# Scraper por rango
python main.py range --query "iphone 13" --location "Lanús" --radius 15 --days 2 --max 50

# Scraper por ciudades
python main.py city --query "iphone 13" --cities "Lanús,CABA,Quilmes" --days 2 --max 50

# Login manual (fallback si Edge no funciona)
python main.py --login
```

## Flags de enriquecimiento de detalle

```bash
# Paralelo (default): 4 pestañas simultáneas — ~4x más rápido que secuencial
python main.py range --query "..." --location "..." --concurrency 4

# Cambiar concurrencia (más tabs = más rápido, más riesgo de detección)
python main.py range --query "..." --location "..." --concurrency 6

# Secuencial: una pestaña, una a la vez, con delay entre cada posteo
python main.py range --query "..." --location "..." --sequential

# Sin detalle: solo datos de la card (más rápido, sin descripción)
python main.py range --query "..." --location "..." --no-detail
```

## Arquitectura

```
main.py                  CLI entry point (argparse)
session/manager.py       Gestión de sesión: Edge profile, cookies, verificación
scrapers/
  base_scraper.py        Playwright: navegación, scroll infinito, extracción raw
  range_scraper.py       Geocoding → URL lat/lon/radius → filtros post-scraping
  city_scraper.py        Iteración por ciudad → slug → dedup global
  detail_enricher.py     Dos estrategias de detalle: enrich_sequential / enrich_parallel
parsers/
  post_parser.py         Selector a[href*="/marketplace/item/"] → dict raw
  location_parser.py     "Ciudad · hace 2h" → (ciudad, tiempo)
filters/
  date_filter.py         Filtra por listed_at_estimated >= cutoff
  location_filter.py     Enriquece distance_km (Haversine) + filtra por radio
  deduplicator.py        Dedup por post_id extraído de URL
normalizers/
  city_normalizer.py     Texto → canónico, ALIASES, slug de FB Marketplace
  date_normalizer.py     "hace N tiempo" → datetime estimado
utils/
  geo.py                 GeoUtils: geocode (con caché) + haversine
  text.py                TextUtils: precio numérico, post_id desde URL, limpieza
  logger.py              Logging a consola + logs/scrapper.log
storage/
  json_storage.py        Guarda/carga resultados JSON en data/
config/settings.py       Todos los parámetros vía .env
models/
  inputs.py              RangeSearchInput, CitySearchInput (Pydantic)
  post.py                MarketplacePost (Pydantic)
```

## Sesión de Facebook

**Método recomendado: perfil de Edge existente**

El `SessionManager` soporta dos modos:

1. **Edge profile (preferido):** Playwright levanta Edge con el perfil real del usuario, donde FB ya está logueado. Requiere que Edge esté cerrado al momento del scraping. Ruta del perfil: `C:\Users\Administrator\AppData\Local\Microsoft\Edge\User Data\Default`

2. **Cookies exportadas (fallback):** Correr `python main.py --import-edge-session` exporta las cookies de FB desde Edge a `cookies/session.json`. Después Playwright puede correr en headless sin necesitar el perfil.

3. **Login manual:** `python main.py --login` abre browser y espera que el usuario logee.

Las cookies se guardan en `cookies/session.json` (gitignored). Nunca se guardan credenciales.

## Output

Cada run guarda un **CSV** en `data/` con columnas aplanadas (listo para Excel/Sheets):

```
post_id, title, price, price_numeric, location_text, normalized_city, distance_km,
listed_text, listed_at_estimated, url, image, seller_name, description,
scraped_at, scraper_type, query, center_location, radius_km, city, days_recent
```

- Encoding: **UTF-8 con BOM** (`utf-8-sig`) — Excel lo abre directamente sin configurar
- `search_context` se aplana: `center_location` y `radius_km` para range; `city` para city scraper
- `description` siempre vacío en v1 (requiere entrar al detalle de cada post — ver nota abajo)

## Nota sobre `description`

La descripción **no está disponible en las cards de búsqueda**. FB solo muestra en el listado: precio, título, ubicación e imagen thumbnail. Para obtener la descripción hay que navegar a cada URL de post individual. Esto está planificado para v2 (ver sección correspondiente en CLAUDE.md).

## Puntos frágiles y cómo manejarlos

| Problema | Síntoma | Solución |
|---|---|---|
| FB cambia selectores CSS | `PostParser` no extrae posts | El selector `a[href*="/marketplace/item/"]` es estable (depende de URL, no de clases). Si falla, revisar `parsers/post_parser.py` |
| Precio incluye título y ubicación | `price = "$100.000 Notebook Lanús, BA"` | Bug conocido y resuelto: `TextUtils.clean()` preserva `\n` ahora. Si vuelve a pasar, el parser single-line extrae precio por regex desde el inicio y ubicación por regex desde el final |
| `price_numeric` absurdo (ej: `2500040000`) | Dos precios en el campo | `extract_price_numeric` ahora lee SOLO el primer precio con regex. Sanity check: valores > 100M se descartan |
| Sesión expirada | Redirect a `/login` al navegar | Reabrir Edge, navegar a FB, correr `--import-edge-session` |
| Geocoding falla | `distance_km = None` en todos los posts | Nominatim tiene rate limit de 1 req/s. El caché en memoria lo mitiga. Para zonas muy locales (barrios), usar la ciudad madre |
| `daysSincePosted` ignorado por FB | Posts muy viejos en resultados | Normal. `DateFilter` en código es el filtro real y confiable |
| FB detecta automatización | CAPTCHA o redirect | Aumentar `MIN_DELAY`/`MAX_DELAY` en `.env`. Asegurarse de `HEADLESS=false` |

## Configuración (.env)

```env
HEADLESS=false           # true solo para producción validada
MIN_DELAY=1.5
MAX_DELAY=3.5
INTER_CITY_DELAY=3.0
LOG_LEVEL=INFO
```

## Lo que NO hace la v1 (planificado para v2)

- Entrar al detalle de cada post para extraer descripción y nombre del vendedor
- Ejecución concurrente del CityScraper (`asyncio.gather` + `Semaphore`)
- Búsquedas satélite de fallback si RangeScraper devuelve pocos resultados
- Soporte de proxies rotativos
- Storage en SQLite
- Filtros de precio (min/max) en el input
