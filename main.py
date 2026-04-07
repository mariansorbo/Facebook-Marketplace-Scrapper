"""
Facebook Marketplace Scrapper — CLI Entry Point

Uso:
    # Login inicial (solo una vez):
    python main.py --login

    # Scraper por rango:
    python main.py range --query "iphone 13" --location "Lanús" --radius 15 --days-old 2 --max 50

    # Scraper por ciudades:
    python main.py city --query "iphone 13" --cities "Lanús,CABA,Quilmes" --days-old 2 --max 50
"""

import argparse
import asyncio
import sys
from pathlib import Path

# Forzar UTF-8 en stdout para soportar tildes y símbolos en Windows
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from playwright.async_api import async_playwright

from config.settings import settings
from models.inputs import RangeSearchInput, CitySearchInput
from session.manager import SessionManager
from session.context_loader import load_best_context
from scrapers.range_scraper import RangeScraper
from scrapers.city_scraper import CityScraper
from storage.csv_storage import CSVStorage
from utils.logger import get_logger

logger = get_logger("main")


# ──────────────────────────────────────────────────────────────
# Comandos
# ──────────────────────────────────────────────────────────────

async def cmd_login() -> None:
    """Flujo de login manual para guardar cookies."""
    manager = SessionManager()
    await manager.login_and_save()


async def cmd_import_edge_session() -> None:
    """Importa la sesión de FB desde el perfil de Edge y guarda las cookies."""
    manager = SessionManager()
    await manager.import_edge_session()
    print("\nSesión importada. Ya podés correr los scrapers.")
    print("Las cookies están en: cookies/session.json")


async def cmd_range(args: argparse.Namespace) -> None:
    """Ejecuta el scraper por rango."""
    posts: list = []
    days_recent = None if args.days_old == 0 else args.days_old
    search_input = RangeSearchInput(
        query=args.query,
        center_location=args.location,
        radius_km=args.radius,
        days_recent=days_recent,
        max_posts=args.max,
    )

    async with async_playwright() as p:
        manager = SessionManager(playwright_instance=p)
        context = await load_best_context(manager)

        valid = await manager.verify_session(context)
        if not valid:
            logger.error(
                "Sesión expirada o inválida.\n"
                "Opciones:\n"
                "  python main.py --import-edge-session\n"
                "  python main.py --login"
            )
            sys.exit(1)

        try:
            scraper = RangeScraper(context)
            posts = await scraper.scrape(
                search_input,
                fetch_details=not args.no_detail,
                parallel=not args.sequential,
                max_concurrent=args.concurrency,
            )

            # Guardar resultados
            storage = CSVStorage()
            filepath = storage.save(
                posts,
                scraper_type="range",
                query=search_input.query,
            )

            # Mostrar resumen en consola
            from rich.console import Console
            from rich.rule import Rule
            _c = Console(force_terminal=True, legacy_windows=False)
            _c.print()
            _c.print(Rule("[bold white]RESULTADOS — Scraper por Rango[/bold white]", style="bright_blue"))
            _c.print(f"  [dim]Query:[/dim]       [bold]{search_input.query}[/bold]")
            _c.print(f"  [dim]Centro:[/dim]      {search_input.center_location}  · radio {search_input.radius_km} km")
            _c.print(f"  [dim]Posts:[/dim]       [bold]{len(posts)}[/bold]")
            _c.print(f"  [dim]Guardado en:[/dim] {filepath}")
            _c.print(Rule(style="bright_blue"))
            _print_posts_summary(posts)

        finally:
            await manager.close()

    # Análisis IA (fuera del context manager — browser ya cerrado)
    _run_congruence_analysis(posts)


async def cmd_city(args: argparse.Namespace) -> None:
    """Ejecuta el scraper por ciudades."""
    posts: list = []
    cities = [c.strip() for c in args.cities.split(",") if c.strip()]

    days_recent = None if args.days_old == 0 else args.days_old
    search_input = CitySearchInput(
        query=args.query,
        cities=cities,
        days_recent=days_recent,
        max_posts_per_city=args.max,
        max_posts_total=args.total,
    )

    async with async_playwright() as p:
        manager = SessionManager(playwright_instance=p)
        context = await load_best_context(manager)

        valid = await manager.verify_session(context)
        if not valid:
            logger.error(
                "Sesión expirada o inválida.\n"
                "Opciones:\n"
                "  python main.py --import-edge-session\n"
                "  python main.py --login"
            )
            sys.exit(1)

        try:
            scraper = CityScraper(context)
            posts = await scraper.scrape(
                search_input,
                fetch_details=not args.no_detail,
                parallel=not args.sequential,
                max_concurrent=args.concurrency,
            )

            # Guardar resultados
            storage = CSVStorage()
            filepath = storage.save(
                posts,
                scraper_type="city",
                query=search_input.query,
            )

            # Mostrar resumen en consola
            from rich.console import Console
            from rich.rule import Rule
            _c = Console(force_terminal=True, legacy_windows=False)
            _c.print()
            _c.print(Rule("[bold white]RESULTADOS — Scraper por Ciudades[/bold white]", style="bright_blue"))
            _c.print(f"  [dim]Query:[/dim]       [bold]{search_input.query}[/bold]")
            _c.print(f"  [dim]Ciudades:[/dim]    {', '.join(search_input.cities)}")
            _c.print(f"  [dim]Posts:[/dim]       [bold]{len(posts)}[/bold]")
            _c.print(f"  [dim]Guardado en:[/dim] {filepath}")
            _c.print(Rule(style="bright_blue"))
            _print_posts_summary(posts)

        finally:
            await manager.close()

    # Análisis IA (fuera del context manager — browser ya cerrado)
    _run_congruence_analysis(posts)


def _fmt_price(n: float | None) -> str:
    """Precio en formato argentino: $45.000"""
    if n is None:
        return "sin precio"
    return "$" + f"{int(n):,}".replace(",", ".")


def _clean_location(text: str | None) -> str:
    """Quita prefijos de FB como 'Publicado en ' de la ubicación."""
    if not text:
        return ""
    for prefix in ("Publicado en ", "Publicado en", "Located in ", "Located in"):
        text = text.replace(prefix, "")
    return text.strip()


def _price_color(value: float, prices: list[float]) -> str:
    """Devuelve color según posición del precio en el rango total."""
    if not prices or len(prices) < 3:
        return "bold green"
    third = (max(prices) - min(prices)) / 3
    if value <= min(prices) + third:
        return "bold green"
    if value <= min(prices) + 2 * third:
        return "bold yellow"
    return "bold red"


def _fmt_url_cell(clean_url: str):
    """
    Texto fijo «URL» con hipervínculo OSC 8 al destino real (no se muestra la URL).
    """
    from rich.text import Text

    if not clean_url:
        return Text("—", style="dim")

    return Text("URL", style=f"bold cyan underline link {clean_url}")


def _fmt_listed_cell(post):
    """Texto relativo de FB + fecha estimada (solo día, sin hora)."""
    from rich.text import Text

    lt = (post.listed_text or "").strip()
    est = post.listed_at_estimated
    date_only = est.strftime("%Y-%m-%d") if est else None

    if lt and date_only:
        t = Text(lt)
        t.append("\n")
        t.append(date_only, style="dim italic")
        return t
    if lt:
        return Text(lt)
    if date_only:
        return Text(date_only, style="dim italic")
    return Text("—", style="dim italic")


def _print_posts_summary(
    posts,
    *,
    busqueda_labels: list[str] | None = None,
) -> None:
    """
    Tabla rich: #, [BUSQUEDA], PRECIO, TITULO, URL, HACE, UBICACION, DESCRIPCION.
    Si busqueda_labels tiene la misma longitud que posts, se muestra la columna BUSQUEDA.
    Ordenada por precio ASC. Filas alternadas en color. Links clickeables.
    """
    from rich.console import Console
    from rich.table import Table
    from rich.text import Text
    from rich import box

    console = Console(force_terminal=True, legacy_windows=False)

    if not posts:
        console.print("  [dim](sin resultados)[/dim]")
        return

    show_busqueda = (
        busqueda_labels is not None and len(busqueda_labels) == len(posts)
    )
    if show_busqueda:
        combined = list(zip(posts, busqueda_labels, strict=True))
        combined.sort(
            key=lambda x: (x[0].price_numeric is None, x[0].price_numeric or 0)
        )
        with_price_pairs = [(p, b) for p, b in combined if p.price_numeric is not None]
        without_price_pairs = [(p, b) for p, b in combined if p.price_numeric is None]
    else:
        sorted_posts = sorted(
            posts,
            key=lambda p: (p.price_numeric is None, p.price_numeric or 0),
        )
        with_price_pairs = [(p, "") for p in sorted_posts if p.price_numeric is not None]
        without_price_pairs = [
            (p, "") for p in sorted_posts if p.price_numeric is None
        ]

    prices = [p.price_numeric for p, _ in with_price_pairs]

    # ── Definir tabla ──
    table = Table(
        box=box.SIMPLE_HEAVY,
        show_lines=True,
        header_style="bold white on grey23",
        border_style="grey50",
        show_edge=True,
        expand=False,
        padding=(0, 1),
    )

    w = settings
    table.add_column(
        "#", width=w.preview_col_num, justify="right", no_wrap=True, style="dim"
    )
    if show_busqueda:
        table.add_column(
            "BUSQUEDA",
            width=24,
            overflow="fold",
            no_wrap=False,
            style="cyan",
        )
    table.add_column(
        "PRECIO", width=w.preview_col_price, justify="right", no_wrap=True
    )
    table.add_column(
        "TITULO", width=w.preview_col_title, overflow="fold", no_wrap=False
    )
    table.add_column(
        "URL",
        width=w.preview_col_url,
        justify="center",
        overflow="crop",
        no_wrap=True,
    )
    table.add_column(
        "HACE",
        width=w.preview_col_listed,
        overflow="fold",
        no_wrap=False,
        style="dim",
    )
    table.add_column(
        "UBICACION", width=w.preview_col_location, overflow="fold", no_wrap=False
    )
    table.add_column(
        "DESCRIPCION",
        ratio=w.preview_col_description_ratio,
        overflow="fold",
        no_wrap=False,
    )

    # Estilos de fila alternados
    ROW_BG = ("", "on grey7")

    def make_row(idx: int, post, busqueda_text: str = "") -> None:
        bg = ROW_BG[idx % 2]

        # Precio con color por rango
        if post.price_numeric is not None:
            color = _price_color(post.price_numeric, prices)
            price_cell = Text(_fmt_price(post.price_numeric), style=f"{color} {bg}".strip())
        else:
            price_cell = Text("sin precio", style=f"dim italic {bg}".strip())

        # Título
        title = post.title or ""

        clean_url = (post.url or "").split("?")[0]
        url_cell = _fmt_url_cell(clean_url)

        listed_cell = _fmt_listed_cell(post)

        # Ubicación limpia
        location = _clean_location(post.location_detail or post.location_text or "")

        # Descripción completa — rich wraps automáticamente
        description = (post.description or "").strip()

        row_cells = [str(idx), price_cell, title, url_cell, listed_cell, location, description]
        if show_busqueda:
            row_cells.insert(1, busqueda_text or "—")

        table.add_row(*row_cells, style=bg)

    # ── Filas con precio ──
    for i, (post, bq) in enumerate(with_price_pairs, 1):
        make_row(i, post, bq)

    # ── Separador visual + filas sin precio ──
    if with_price_pairs and without_price_pairs:
        table.add_section()

    offset = len(with_price_pairs)
    for i, (post, bq) in enumerate(without_price_pairs, offset + 1):
        make_row(i, post, bq)

    # ── Imprimir ──
    console.print()
    console.print(table)

    # ── Estadísticas ──
    if prices:
        console.print(
            f"  [dim]Total: {len(posts)}[/dim]"
            f"  [dim]·  Con precio: {len(prices)}[/dim]"
            f"  [dim]·  Mín:[/dim] [bold green]{_fmt_price(min(prices))}[/bold green]"
            f"  [dim]·  Máx:[/dim] [bold red]{_fmt_price(max(prices))}[/bold red]"
            f"  [dim]·  Promedio:[/dim] [bold yellow]{_fmt_price(int(sum(prices)/len(prices)))}[/bold yellow]"
        )
    else:
        console.print(f"  [dim]Total: {len(posts)} posts — sin precios disponibles[/dim]")
    with_listed = sum(1 for p in posts if (p.listed_text or "").strip() or p.listed_at_estimated)
    console.print(
        f"  [dim]Con dato de antigüedad (texto o fecha): {with_listed}/{len(posts)}[/dim]"
    )
    console.print()


# ──────────────────────────────────────────────────────────────
# Análisis de congruencia (Groq IA)
# ──────────────────────────────────────────────────────────────

def _print_congruence_table(results: list[tuple]) -> None:
    """
    Tabla final del análisis IA.
    results = [(post, label, analisis), ...]  — solo SI + No definido
    Ordenada por precio ASC.
    """
    from rich.console import Console
    from rich.table import Table
    from rich.text import Text
    from rich.rule import Rule
    from rich import box

    console = Console(force_terminal=True, legacy_windows=False)

    if not results:
        console.print("  [dim](sin resultados congruentes)[/dim]")
        return

    # Ordenar por precio
    results = sorted(
        results,
        key=lambda x: (x[0].price_numeric is None, x[0].price_numeric or 0),
    )

    prices = [p.price_numeric for p, _, _ in results if p.price_numeric is not None]

    table = Table(
        box=box.SIMPLE_HEAVY,
        show_lines=True,
        header_style="bold white on grey23",
        border_style="bright_green",
        show_edge=True,
        expand=False,
        padding=(0, 1),
    )

    table.add_column("#",          width=3,  justify="right",  no_wrap=True,  style="dim")
    table.add_column("RESULTADO",  width=10, justify="center", no_wrap=True)
    table.add_column("PRECIO",     width=13, justify="right",  no_wrap=True)
    table.add_column("TITULO",     width=30, overflow="fold",  no_wrap=False)
    table.add_column("URL",        width=6,  justify="center", no_wrap=True)
    table.add_column("UBICACION",  width=22, overflow="fold",  no_wrap=False)
    table.add_column("DESCRIPCION", width=30, overflow="fold", no_wrap=False)
    table.add_column("ANALISIS IA", ratio=1,  overflow="fold", no_wrap=False)

    ROW_BG = ("", "on grey7")

    for i, (post, label, analisis) in enumerate(results, 1):
        bg = ROW_BG[i % 2]

        # Etiqueta de resultado con color
        if label == "SI":
            label_cell = Text("SI", style=f"bold green {bg}".strip())
        else:
            label_cell = Text("indefinido", style=f"bold yellow {bg}".strip())

        # Precio
        if post.price_numeric is not None:
            color = _price_color(post.price_numeric, prices)
            price_cell = Text(_fmt_price(post.price_numeric), style=f"{color} {bg}".strip())
        else:
            price_cell = Text("sin precio", style=f"dim italic {bg}".strip())

        # URL
        clean_url = (post.url or "").split("?")[0]
        url_cell = Text("URL", style=f"bold cyan underline link {clean_url}") if clean_url else Text("—", style="dim")

        location = _clean_location(post.location_detail or post.location_text or "")
        description = (post.description or "").strip()
        analisis_text = (analisis or "").strip()

        table.add_row(
            str(i), label_cell, price_cell,
            post.title or "", url_cell,
            location, description, analisis_text,
            style=bg,
        )

    console.print()
    console.print(Rule("[bold white]ANALISIS FINAL — Posts Congruentes[/bold white]", style="bright_green"))
    console.print(table)

    total_si = sum(1 for _, l, _ in results if l == "SI")
    total_indef = sum(1 for _, l, _ in results if l != "SI")
    console.print(
        f"  [bold green]SI: {total_si}[/bold green]"
        f"  [bold yellow]  Indefinidos: {total_indef}[/bold yellow]"
        f"  [dim]  (descartados: no mostrados)[/dim]"
    )
    console.print()


def _run_congruence_analysis(posts: list) -> None:
    """
    Flujo interactivo post-scraping:
    1. Pregunta si se quiere análisis IA
    2. Pide explicación al usuario
    3. Llama a Groq para cada post
    4. Muestra tabla con SI + No definido
    """
    from rich.console import Console
    from rich.progress import Progress, SpinnerColumn, TextColumn, BarColumn, TaskProgressColumn

    console = Console(force_terminal=True, legacy_windows=False)

    if not posts:
        return

    # ── Pregunta inicial ──
    console.print()
    try:
        answer = input("¿Querés hacer un análisis inteligente con IA? (Y/n): ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        return

    if answer not in ("y", "yes", "s", "si", "sí", ""):
        return

    # ── Pedir explicación ──
    console.print(
        "  [dim]La explicación le da contexto a la IA para filtrar mejor los resultados.[/dim]"
    )
    console.print(
        "  [dim]Ejemplo: 'pedal de volumen pasivo para guitarra eléctrica, no quiero distorsiones'[/dim]"
    )
    try:
        explicacion = input("¿Qué estás buscando exactamente?: ").strip()
    except (EOFError, KeyboardInterrupt):
        return

    if not explicacion:
        console.print("[yellow]Sin explicación. Análisis cancelado.[/yellow]")
        return

    # ── Cargar .env para GROQ_API_KEY ──
    try:
        from dotenv import load_dotenv
        load_dotenv(Path(__file__).resolve().parent / ".env", encoding="utf-8")
    except ImportError:
        pass

    # ── Obtener cliente Groq ──
    try:
        from jobs.congruence_audit_groq import _groq_client_and_model, _evaluar_fila
        client, model = _groq_client_and_model()
    except RuntimeError as e:
        console.print(f"[red]{e}[/red]")
        return
    except ImportError:
        console.print("[red]Falta instalar groq: pip install groq[/red]")
        return

    # ── Analizar cada post ──
    console.print(f"\n  Analizando [bold]{len(posts)}[/bold] posts con Groq...\n")

    results = []
    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        TaskProgressColumn(),
        console=console,
        transient=False,
    ) as progress:
        task = progress.add_task("Analizando...", total=len(posts))
        for post in posts:
            label, analisis = _evaluar_fila(
                client, model,
                explicacion,
                post.title or "",
                post.description or "",
            )
            results.append((post, label, analisis))
            status = "[green]SI[/green]" if label == "SI" else (
                "[yellow]indef[/yellow]" if label == "No definido" else "[dim]NO[/dim]"
            )
            progress.update(
                task,
                advance=1,
                description=f"{status}  {(post.title or '')[:45]}",
            )

    # ── Filtrar solo SI + No definido ──
    relevantes = [(p, l, a) for p, l, a in results if l in ("SI", "No definido")]
    descartados = len(results) - len(relevantes)

    console.print(
        f"\n  Resultado: [bold green]{sum(1 for _,l,_ in results if l=='SI')} SI[/bold green]"
        f"  [bold yellow]{sum(1 for _,l,_ in results if l=='No definido')} indefinidos[/bold yellow]"
        f"  [dim]{descartados} descartados[/dim]"
    )

    _print_congruence_table(relevantes)


# ──────────────────────────────────────────────────────────────
# CLI
# ──────────────────────────────────────────────────────────────

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fbm-scrapper",
        description="Facebook Marketplace Scrapper",
    )

    parser.add_argument(
        "--login",
        action="store_true",
        help="Login manual en Chromium para guardar cookies",
    )
    parser.add_argument(
        "--import-edge-session",
        dest="import_edge_session",
        action="store_true",
        help="Importar sesión activa de Facebook desde el perfil de Edge (RECOMENDADO)",
    )

    subparsers = parser.add_subparsers(dest="command")

    # ── Subcomando: range ──
    range_parser = subparsers.add_parser("range", help="Scraper por rango geográfico")
    range_parser.add_argument("--query", required=True, help="Término de búsqueda")
    range_parser.add_argument("--location", required=True, help="Ubicación central (ej: 'Lanús')")
    range_parser.add_argument("--radius", type=int, default=15, help="Radio en km (default: 15)")
    range_parser.add_argument(
        "--days-old",
        "--days",
        dest="days_old",
        type=int,
        default=1,
        metavar="N",
        help="Publicaciones de los últimos N días (default: 1). Use 0 para desactivar el filtro.",
    )
    range_parser.add_argument("--max", type=int, default=50, help="Máximo de posts (default: 50)")
    range_parser.add_argument("--no-detail", dest="no_detail", action="store_true", help="No entrar a cada posteo (mas rapido, sin descripcion)")
    range_parser.add_argument("--sequential", dest="sequential", action="store_true", help="Enriquecer de forma secuencial en vez de paralela")
    range_parser.add_argument("--concurrency", type=int, default=4, help="Pestanas simultaneas en modo paralelo (default: 4)")

    # ── Subcomando: city ──
    city_parser = subparsers.add_parser("city", help="Scraper por lista de ciudades")
    city_parser.add_argument("--query", required=True, help="Término de búsqueda")
    city_parser.add_argument("--cities", required=True, help="Ciudades separadas por coma: 'Lanús,CABA,Quilmes'")
    city_parser.add_argument(
        "--days-old",
        "--days",
        dest="days_old",
        type=int,
        default=1,
        metavar="N",
        help="Publicaciones de los últimos N días (default: 1). Use 0 para desactivar el filtro.",
    )
    city_parser.add_argument("--max", type=int, default=50, help="Máximo de posts por ciudad (default: 50)")
    city_parser.add_argument("--total", type=int, default=None, help="Cap global de posts totales")
    city_parser.add_argument("--no-detail", dest="no_detail", action="store_true", help="No entrar a cada posteo (mas rapido, sin descripcion)")
    city_parser.add_argument("--sequential", dest="sequential", action="store_true", help="Enriquecer de forma secuencial en vez de paralela")
    city_parser.add_argument("--concurrency", type=int, default=4, help="Pestanas simultaneas en modo paralelo (default: 4)")

    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()

    if args.login:
        asyncio.run(cmd_login())
        return

    if args.import_edge_session:
        asyncio.run(cmd_import_edge_session())
        return

    if args.command == "range":
        asyncio.run(cmd_range(args))
    elif args.command == "city":
        asyncio.run(cmd_city(args))
    else:
        parser.print_help()
        sys.exit(0)


if __name__ == "__main__":
    main()
