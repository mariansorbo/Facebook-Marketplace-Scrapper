"""
Ejecución diaria del scraper (rango) + CSV + Excel histórico.
Pensado para Airflow / cron / Docker (sin tabla Rich salvo que FBM_PREVIEW=1).
"""

from __future__ import annotations

import asyncio
import os
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from playwright.async_api import async_playwright

from config.search_templates import list_template_ids, merge_daily_config
from session.context_loader import load_best_context
from models.inputs import RangeSearchInput
from models.post import MarketplacePost
from session.manager import SessionManager
from scrapers.range_scraper import RangeScraper
from storage.csv_storage import CSVStorage
from storage.excel_history import upsert_posts_excel
from utils.logger import get_logger

logger = get_logger("jobs.daily_scrape")


@dataclass
class DailyRangeConfig:
    template_id: str
    busqueda: str
    explicacion: str
    query: str
    center_location: str
    radius_km: int = 15
    days_old: int = 1
    max_posts: int = 50
    no_detail: bool = False
    sequential: bool = False
    concurrency: int = 4
    excel_path: Path | None = None
    save_csv: bool = True
    preview_table: bool = False

    @classmethod
    def from_env(cls) -> DailyRangeConfig:
        """
        Base: `config/templates_busqueda.yaml` según FBM_TEMPLATE_ID.
        Variables FBM_* definidas (no vacías) pisan al template.
        """
        root_env = os.environ.get("FBM_PROJECT_ROOT", "").strip()
        root = Path(root_env) if root_env else Path(__file__).resolve().parent.parent
        m = merge_daily_config(root)
        return cls(
            template_id=m["template_id"],
            busqueda=m["busqueda"],
            explicacion=m["explicacion"],
            query=m["query"],
            center_location=m["center_location"],
            radius_km=m["radius_km"],
            days_old=m["days_old"],
            max_posts=m["max_posts"],
            no_detail=m["no_detail"],
            sequential=m["sequential"],
            concurrency=m["concurrency"],
            excel_path=m["excel_path"],
            save_csv=m["save_csv"],
            preview_table=m["preview_table"],
        )


async def scrape_posts_async(config: DailyRangeConfig | None = None) -> list[MarketplacePost]:
    """
    Solo Playwright + scrape (sin CSV ni Excel). Para Airflow u otros pipelines multi-paso.
    """
    cfg = config or DailyRangeConfig.from_env()
    days_recent = None if cfg.days_old == 0 else cfg.days_old
    search_input = RangeSearchInput(
        query=cfg.query,
        center_location=cfg.center_location,
        radius_km=cfg.radius_km,
        days_recent=days_recent,
        max_posts=cfg.max_posts,
    )

    async with async_playwright() as p:
        manager = SessionManager(playwright_instance=p)
        context = await load_best_context(manager)

        valid = await manager.verify_session(context)
        if not valid:
            await manager.close()
            raise RuntimeError(
                "Sesión inválida o expirada. En el host: python main.py --import-edge-session"
            )

        try:
            scraper = RangeScraper(context)
            posts = await scraper.scrape(
                search_input,
                fetch_details=not cfg.no_detail,
                parallel=not cfg.sequential,
                max_concurrent=cfg.concurrency,
            )
            return posts
        finally:
            await manager.close()


def _persist_range_results(cfg: DailyRangeConfig, posts: list[MarketplacePost]) -> dict:
    """CSV + Excel según cfg."""
    csv_path: Path | None = None
    excel_path: Path | None = cfg.excel_path

    if cfg.save_csv:
        storage = CSVStorage()
        csv_path = storage.save(
            posts,
            scraper_type="range",
            query=cfg.query,
        )

    if excel_path:
        upsert_posts_excel(
            posts,
            excel_path,
            run_time=datetime.utcnow(),
            busqueda=cfg.busqueda,
            explicacion=cfg.explicacion,
        )

    return {
        "posts_count": len(posts),
        "csv_path": str(csv_path) if csv_path else None,
        "excel_path": str(excel_path) if excel_path else None,
        "template_id": cfg.template_id,
        "busqueda": cfg.busqueda,
        "explicacion": cfg.explicacion,
        "query": cfg.query,
        "run_at": datetime.utcnow().replace(microsecond=0).isoformat() + "Z",
    }


async def run_daily_range(config: DailyRangeConfig | None = None) -> dict:
    """
    Ejecuta scrape por rango, guarda CSV y upsert en Excel.

    Returns:
        dict con paths y conteos (serializable para XCom).
    """
    cfg = config or DailyRangeConfig.from_env()
    posts = await scrape_posts_async(cfg)
    out = _persist_range_results(cfg, posts)

    if cfg.preview_table:
        from main import _print_posts_summary

        labels = [cfg.busqueda] * len(posts)
        _print_posts_summary(posts, busqueda_labels=labels)

    return out


async def run_all_templates_async(*, show_preview: bool = True) -> dict:
    """
    Todos los ids de templates_busqueda.yaml en serie (un Playwright por template).
    Preview al final con columna BUSQUEDA si show_preview.
    """
    from main import _print_posts_summary

    template_ids = list_template_ids()
    all_posts: list[MarketplacePost] = []
    all_busq: list[str] = []
    runs: list[dict] = []

    for tid in template_ids:
        os.environ["FBM_TEMPLATE_ID"] = tid
        cfg = DailyRangeConfig.from_env()
        logger.info(
            f"all-templates: id={cfg.template_id!r} busqueda={cfg.busqueda!r} "
            f"query={cfg.query!r}"
        )
        posts = await scrape_posts_async(cfg)
        runs.append(_persist_range_results(cfg, posts))
        for _p in posts:
            all_posts.append(_p)
            all_busq.append(cfg.busqueda)

    if show_preview:
        _print_posts_summary(all_posts, busqueda_labels=all_busq)

    return {
        "mode": "all_templates",
        "templates_count": len(template_ids),
        "total_posts": len(all_posts),
        "runs": runs,
    }


def run_daily_range_sync(config: DailyRangeConfig | None = None) -> dict:
    """Wrapper síncrono para PythonOperator / CLI."""
    return asyncio.run(run_daily_range(config))


def run_all_templates_sync(*, show_preview: bool = True) -> dict:
    """Wrapper síncrono: todos los templates + preview opcional."""
    return asyncio.run(run_all_templates_async(show_preview=show_preview))


def main() -> None:
    """python -m jobs.daily_scrape [--all-templates] [--no-preview]"""
    import argparse

    root = Path(__file__).resolve().parent.parent
    try:
        from dotenv import load_dotenv

        load_dotenv(root / ".env")
    except ImportError:
        pass
    os.chdir(root)
    if str(Path.cwd()) not in sys.path:
        sys.path.insert(0, str(Path.cwd()))

    parser = argparse.ArgumentParser(
        description="Scrape diario por rango: CSV + Excel (un template o todos).",
    )
    parser.add_argument(
        "--all-templates",
        action="store_true",
        help="Ejecuta cada id de config/templates_busqueda.yaml en serie; muestra preview al final.",
    )
    parser.add_argument(
        "--no-preview",
        action="store_true",
        help="Con --all-templates, no muestra la tabla Rich al final.",
    )
    args = parser.parse_args()

    if args.all_templates:
        out = run_all_templates_sync(show_preview=not args.no_preview)
    else:
        out = run_daily_range_sync()
    print(out)


if __name__ == "__main__":
    main()
