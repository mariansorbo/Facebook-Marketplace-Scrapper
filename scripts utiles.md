# Scripts útiles (ejemplos CMD — Windows)

Abrí **Símbolo del sistema** o **PowerShell**, entrá al proyecto y ejecutá los comandos. Si la ruta tiene espacios, usá comillas como abajo.

## Ir a la carpeta del proyecto

```cmd
cd /d "C:\Users\Administrator\Documents\Facebook Marketplace Scrapper"
```

(Opcional, si ves caracteres raros en la consola:)

```cmd
chcp 65001
```

## Primera vez: dependencias y navegador

```cmd
pip install -r requirements.txt
playwright install msedge
```

## Sesión de Facebook

**Recomendado** — importar cookies desde Edge (Edge debe estar cerrado):

```cmd
python main.py --import-edge-session
```

Login manual (guarda cookies en el proyecto):

```cmd
python main.py --login
```

## Scraper por rango (ubicación + radio en km)

Últimos **7 días**, radio 20 km, hasta 80 resultados:

```cmd
python main.py range --query "pedal volumen" --location "Lanús" --radius 20 --days-old 7 --max 80
```

Solo lo publicado en el **último día** (es el valor por defecto; se muestra explícito):

```cmd
python main.py range --query "iphone 13" --location "CABA" --radius 15 --days-old 1 --max 50
```

**Sin filtro de antigüedad** (equivalente al comportamiento viejo sin `--days`):

```cmd
python main.py range --query "mesa" --location "Quilmes" --days-old 0 --max 100
```

Alias: `--days` es lo mismo que `--days-old`:

```cmd
python main.py range --query "notebook" --location "Rosario" --days 3 --max 30
```

Solo cards (rápido, sin entrar al detalle de cada post):

```cmd
python main.py range --query "bicicleta" --location "La Plata" --no-detail --days-old 14 --max 40
```

Detalle **secuencial** (una pestaña) o más pestañas en paralelo:

```cmd
python main.py range --query "monitor" --location "Lanús" --sequential --days-old 5 --max 25
```

```cmd
python main.py range --query "teclado" --location "CABA" --concurrency 6 --days-old 2 --max 60
```

## Scraper por ciudades

```cmd
python main.py city --query "iphone 13" --cities "Lanús,CABA,Quilmes" --days-old 7 --max 50
```

Con tope global de posts (después de deduplicar):

```cmd
python main.py city --query "silla" --cities "Avellaneda,Lomas de Zamora" --days-old 0 --max 40 --total 100
```

## Ayuda del programa

```cmd
python main.py --help
python main.py range --help
python main.py city --help
```

---

## Apache Airflow + Docker (scraper diario)

Requisitos: **Docker Desktop** en Windows, cookies en `cookies\session.json` (import-edge-session en el host).

En PowerShell, carpeta del proyecto:

```powershell
cd "C:\Users\Administrator\Documents\Facebook Marketplace Scrapper"
```

**Primera vez** — construir imagen e inicializar la base de Airflow:

```powershell
docker compose build
docker compose up airflow-init
```

Si `airflow-init` termina bien (sin error), levantá scheduler y web en segundo plano:

```powershell
docker compose up -d
```

**Interfaz:** [http://localhost:8081](http://localhost:8081) (puerto host por defecto en `docker-compose`). Para usar **8081** en el host: `AIRFLOW_WEBSERVER_PORT=8081` en `.env`. Usuario `airflow`, contraseña `airflow`.

**DAG:** `fbm_marketplace_daily` — `@daily`, **una rama Airflow por cada template** en `config/templates_busqueda.yaml` (mapeo dinámico). Columna Excel `busqueda` = campo `busqueda` del YAML (o el id). Overrides: `FBM_*` en `.env` / compose.

**Parar todo:**

```powershell
docker compose down
```

(Borrar también la base Postgres: `docker compose down -v`.)

**Probar el job sin Airflow** (misma lógica que el DAG):

```powershell
python -m jobs.daily_scrape
```
