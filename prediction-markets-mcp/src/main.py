"""Apify Actor: Prediction Markets Live Odds & Arbitrage API (MCP Ready)."""
from __future__ import annotations

import asyncio
from typing import Any

import httpx
from apify import Actor

from .markets import (
    VALID_PLATFORMS,
    fetch_kalshi,
    fetch_manifold,
    fetch_polymarket,
    filter_and_sort_markets,
)

HEADERS = {
    "User-Agent": "PredictionMarketsMCP/1.0 (+https://github.com/dannischros-star/apify-mcp-actors)",
    "Accept": "application/json",
}


async def main() -> None:
    async with Actor:
        inp: dict[str, Any] = await Actor.get_input() or {}
        query = str(inp.get("query") or "").strip()
        raw_platforms = inp.get("platforms") or list(VALID_PLATFORMS)
        platforms = [
            str(p).strip().lower()
            for p in raw_platforms
            if str(p).strip().lower() in VALID_PLATFORMS
        ]
        if not platforms:
            platforms = list(VALID_PLATFORMS)

        min_volume = max(0.0, float(inp.get("minVolumeUsd") or 0.0))
        min_liquidity = max(0.0, float(inp.get("minLiquidityUsd") or 0.0))
        exclude_parlays = bool(inp.get("excludeParlays", True))
        sort_by = str(inp.get("sortBy") or "volume_24h").strip().lower()
        max_results = max(1, min(int(inp.get("maxResults") or 30), 200))

        per_platform = max(15, min(max_results, 100))
        Actor.log.info(
            f"Querying prediction markets platforms={platforms} query={query!r} maxResults={max_results}"
        )

        platform_stats: dict[str, Any] = {}
        raw_rows: list[dict[str, Any]] = []

        async with httpx.AsyncClient(
            headers=HEADERS,
            timeout=httpx.Timeout(25.0, connect=12.0),
            follow_redirects=True,
        ) as client:
            tasks: list[tuple[str, Any]] = []
            for plat in platforms:
                if plat == "polymarket":
                    tasks.append((plat, fetch_polymarket(client, query=query, limit=per_platform)))
                elif plat == "kalshi":
                    tasks.append(
                        (
                            plat,
                            fetch_kalshi(
                                client, query=query, limit=per_platform, exclude_parlays=exclude_parlays
                            ),
                        )
                    )
                elif plat == "manifold":
                    tasks.append((plat, fetch_manifold(client, query=query, limit=per_platform)))

            results = await asyncio.gather(
                *(asyncio.wait_for(coro, timeout=18.0) for _, coro in tasks),
                return_exceptions=True,
            )
            for (plat, _), outcome in zip(tasks, results):
                if isinstance(outcome, Exception):
                    platform_stats[plat] = {"fetched": 0, "error": type(outcome).__name__}
                    Actor.log.warning(f"Platform {plat} raised {type(outcome).__name__}")
                else:
                    rows, err = outcome
                    platform_stats[plat] = {"fetched": len(rows), "error": err}
                    if err:
                        Actor.log.warning(f"Platform {plat} warning: {err}")
                    raw_rows.extend(rows)

        final_rows = filter_and_sort_markets(
            raw_rows,
            query=query,
            min_volume=min_volume,
            min_liquidity=min_liquidity,
            sort_by=sort_by,
            max_results=max_results,
        )

        if final_rows:
            await Actor.push_data(final_rows, charged_event_name="market-quote")

        summary = {
            "query": query,
            "platformsQueried": platforms,
            "platformStats": platform_stats,
            "rawFetchedCount": len(raw_rows),
            "recordsPushed": len(final_rows),
        }
        await Actor.set_value("SUMMARY", summary)
        Actor.log.info(
            f"Prediction markets scan complete: raw={len(raw_rows)} pushed={len(final_rows)}"
        )
