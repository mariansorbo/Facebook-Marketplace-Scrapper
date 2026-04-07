"""
DetailEnricher — Dos estrategias para enriquecer posts con datos del posteo individual.

SECUENCIAL
  Una sola pestaña. Navega a cada URL de a una, con delay entre cada una.
  - Menor riesgo de detección.
  - Tiempo ≈ N × (carga + delay).

PARALELO
  N pestañas simultáneas controladas por un Semaphore.
  - Mucho más rápido: tiempo ≈ (N / concurrency) × carga.
  - Mayor exposición (más requests simultáneos a FB).
  - Cada pestaña tiene su propia instancia de Page con stealth.

Ambas estrategias:
  - Retornan (lista_posts_enriquecidos, segundos_transcurridos).
  - Preservan el orden original de la lista de entrada.
  - Si un post falla, se conserva sin cambios (no se pierde).
  - Imprimen progreso en tiempo real.
"""

import asyncio
import random
import time
from dataclasses import dataclass

from playwright.async_api import BrowserContext
from playwright_stealth import stealth_async

from config.settings import settings
from models.post import MarketplacePost
from parsers.detail_parser import DetailParser
from utils.logger import get_logger

logger = get_logger(__name__)


# ──────────────────────────────────────────────────────────────
# Resultado con métricas
# ──────────────────────────────────────────────────────────────

@dataclass
class EnrichResult:
    posts: list[MarketplacePost]
    elapsed_s: float
    total: int
    with_description: int
    with_seller: int
    with_location: int
    errors: int
    strategy: str
    concurrency: int          # 1 si secuencial, N si paralelo

    def print_summary(self) -> None:
        rate = self.total / self.elapsed_s if self.elapsed_s > 0 else 0
        print()
        print(f"  {'='*56}")
        print(f"  Enriquecimiento completado")
        print(f"  {'='*56}")
        print(f"  Estrategia  : {self.strategy}")
        if self.concurrency > 1:
            print(f"  Concurrencia: {self.concurrency} pestañas simultáneas")
        print(f"  Posts       : {self.total}")
        print(f"  Con desc    : {self.with_description}/{self.total}")
        print(f"  Con vendedor: {self.with_seller}/{self.total}")
        print(f"  Con ubicac  : {self.with_location}/{self.total}")
        print(f"  Errores     : {self.errors}")
        print(f"  Tiempo      : {self.elapsed_s:.1f}s  ({rate:.2f} posts/s)")
        print(f"  {'='*56}")
        print()


# ──────────────────────────────────────────────────────────────
# Helper compartido
# ──────────────────────────────────────────────────────────────

async def _new_stealth_page(context: BrowserContext):
    page = await context.new_page()
    await stealth_async(page)
    page.set_default_timeout(settings.navigation_timeout)
    return page


# ──────────────────────────────────────────────────────────────
# ESTRATEGIA 1 — Secuencial
# ──────────────────────────────────────────────────────────────

async def enrich_sequential(
    context: BrowserContext,
    posts: list[MarketplacePost],
    show_progress: bool = True,
) -> EnrichResult:
    """
    Enriquece posts de forma secuencial: una sola pestaña, un post a la vez.

    Delay entre posts: settings.detail_page_delay_min – detail_page_delay_max.
    """
    if not posts:
        return EnrichResult([], 0, 0, 0, 0, 0, 0, "SECUENCIAL", 1)

    enriched: list[MarketplacePost] = []
    errors = 0
    total = len(posts)
    t0 = time.perf_counter()

    page = await _new_stealth_page(context)
    try:
        for i, post in enumerate(posts, 1):
            if show_progress:
                label = (post.title or post.post_id)[:48]
                print(f"  [SEQ {i:>3}/{total}] {label:<48}", end="\r", flush=True)

            try:
                detail = await DetailParser.extract(
                    page, post.title, post.url, reference_time=post.scraped_at
                )
                updates = {k: v for k, v in detail.items() if v is not None}
                if updates:
                    post = post.model_copy(update=updates)
            except Exception as e:
                logger.warning(f"[SEQ] Error en post {post.post_id}: {e}")
                errors += 1

            enriched.append(post)

            if i < total:
                delay = random.uniform(
                    settings.detail_page_delay_min,
                    settings.detail_page_delay_max,
                )
                await asyncio.sleep(delay)

    finally:
        await page.close()
        if show_progress:
            print()

    elapsed = time.perf_counter() - t0
    return EnrichResult(
        posts=enriched,
        elapsed_s=elapsed,
        total=total,
        with_description=sum(1 for p in enriched if p.description),
        with_seller=sum(1 for p in enriched if p.seller_name),
        with_location=sum(1 for p in enriched if p.location_detail),
        errors=errors,
        strategy="SECUENCIAL",
        concurrency=1,
    )


# ──────────────────────────────────────────────────────────────
# ESTRATEGIA 2 — Paralelo
# ──────────────────────────────────────────────────────────────

async def enrich_parallel(
    context: BrowserContext,
    posts: list[MarketplacePost],
    max_concurrent: int = 4,
    show_progress: bool = True,
) -> EnrichResult:
    """
    Enriquece posts en paralelo: hasta `max_concurrent` pestañas abiertas
    simultáneamente, controladas por un asyncio.Semaphore.

    Cada pestaña tiene su propia instancia de Page con stealth aplicado.
    El orden de la lista de salida es idéntico al de entrada.

    Args:
        context       : BrowserContext ya autenticado con sesión de FB.
        posts         : Lista de posts a enriquecer.
        max_concurrent: Pestañas simultáneas (recomendado: 3-5).
        show_progress : Mostrar progreso en tiempo real.
    """
    if not posts:
        return EnrichResult([], 0, 0, 0, 0, 0, 0, "PARALELO", max_concurrent)

    total = len(posts)
    semaphore = asyncio.Semaphore(max_concurrent)
    errors = 0
    completed = 0
    lock = asyncio.Lock()
    t0 = time.perf_counter()

    # results[i] = post enriquecido en posición i (preserva orden)
    results: list[MarketplacePost] = list(posts)

    async def fetch_one(index: int, post: MarketplacePost) -> None:
        nonlocal errors, completed

        async with semaphore:
            page = await _new_stealth_page(context)
            try:
                detail = await DetailParser.extract(
                    page, post.title, post.url, reference_time=post.scraped_at
                )
                updates = {k: v for k, v in detail.items() if v is not None}
                if updates:
                    results[index] = post.model_copy(update=updates)
            except Exception as e:
                logger.warning(f"[PAR] Error en post {post.post_id}: {e}")
                async with lock:
                    errors += 1
            finally:
                await page.close()

            async with lock:
                completed += 1
                if show_progress:
                    label = (post.title or post.post_id)[:42]
                    elapsed_now = time.perf_counter() - t0
                    rate = completed / elapsed_now if elapsed_now > 0 else 0
                    print(
                        f"  [PAR {completed:>3}/{total}]"
                        f" {label:<42}"
                        f"  {elapsed_now:>5.1f}s  ({rate:.2f}/s)",
                        end="\r",
                        flush=True,
                    )

    tasks = [fetch_one(i, post) for i, post in enumerate(posts)]
    await asyncio.gather(*tasks)

    if show_progress:
        print()

    elapsed = time.perf_counter() - t0
    enriched = results

    return EnrichResult(
        posts=enriched,
        elapsed_s=elapsed,
        total=total,
        with_description=sum(1 for p in enriched if p.description),
        with_seller=sum(1 for p in enriched if p.seller_name),
        with_location=sum(1 for p in enriched if p.location_detail),
        errors=errors,
        strategy=f"PARALELO",
        concurrency=max_concurrent,
    )
