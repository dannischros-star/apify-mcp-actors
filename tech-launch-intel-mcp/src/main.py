"""Apify Actor: Tech & AI Launch Intelligence API (MCP Ready)."""
from __future__ import annotations

import asyncio
from typing import Any

import httpx
from apify import Actor

from .signals import (
    VALID_SOURCES,
    fetch_devto,
    fetch_github,
    fetch_hackernews,
    fetch_huggingface_papers,
    fetch_lobsters,
    filter_and_sort_signals,
    merge_cross_source,
    score_signals,
)

HEADERS = {
    "User-Agent": "TechLaunchIntelMCP/1.1 (+https://apify.com/topaz_anemone/tech-launch-intel-mcp)",
    "Accept": "application/json",
}


async def main() -> None:
    async with Actor:
        inp: dict[str, Any] = await Actor.get_input() or {}
        query = str(inp.get("query") or "").strip()
        raw_sources = inp.get("sources") or ["hackernews", "github", "huggingface_papers", "devto", "lobsters"]
        sources = [
            str(s).strip().lower()
            for s in raw_sources
            if str(s).strip().lower() in VALID_SOURCES
        ]
        if not sources:
            sources = list(VALID_SOURCES)

        lookback_days = max(1, min(int(inp.get("lookbackDays") or 14), 365))
        min_score = max(0, int(inp.get("minScore") or 0))
        github_language = str(inp.get("githubLanguage") or "").strip()
        devto_tag = str(inp.get("devtoTag") or "").strip()
        sort_by = str(inp.get("sortBy") or "score").strip().lower()
        max_results = max(1, min(int(inp.get("maxResults") or 30), 200))
        github_token = str(inp.get("githubToken") or "").strip()
        balance = bool(inp.get("balanceSources", True))
        merge_dupes = bool(inp.get("mergeCrossSource", True))

        per_source = max(15, min(max_results, 60))
        Actor.log.info(
            f"Collecting tech signals sources={sources} query={query!r} lookbackDays={lookback_days}"
        )

        source_stats: dict[str, Any] = {}
        raw_rows: list[dict[str, Any]] = []

        async with httpx.AsyncClient(
            headers=HEADERS,
            timeout=httpx.Timeout(25.0, connect=12.0),
            follow_redirects=True,
        ) as client:
            tasks: list[tuple[str, Any]] = []
            for src in sources:
                if src == "hackernews":
                    tasks.append(
                        (
                            src,
                            fetch_hackernews(
                                client,
                                query=query,
                                lookback_days=lookback_days,
                                limit=per_source,
                                sort_by=sort_by,
                            ),
                        )
                    )
                elif src == "github":
                    tasks.append(
                        (
                            src,
                            fetch_github(
                                client,
                                query=query,
                                lookback_days=lookback_days,
                                language=github_language,
                                limit=per_source,
                                sort_by=sort_by,
                                token=github_token,
                            ),
                        )
                    )
                elif src == "huggingface_papers":
                    tasks.append((src, fetch_huggingface_papers(client, query=query, limit=per_source, lookback_days=lookback_days)))
                elif src == "lobsters":
                    tasks.append((src, fetch_lobsters(client, query=query, lookback_days=lookback_days, limit=per_source)))
                elif src == "devto":
                    tasks.append(
                        (
                            src,
                            fetch_devto(
                                client,
                                query=query,
                                tag=devto_tag,
                                lookback_days=lookback_days,
                                limit=per_source,
                            ),
                        )
                    )

            results = await asyncio.gather(
                *(asyncio.wait_for(coro, timeout=18.0) for _, coro in tasks),
                return_exceptions=True,
            )
            for (src, _), outcome in zip(tasks, results):
                if isinstance(outcome, Exception):
                    source_stats[src] = {"fetched": 0, "error": type(outcome).__name__}
                    Actor.log.warning(f"Source {src} raised {type(outcome).__name__}")
                else:
                    rows, err = outcome
                    source_stats[src] = {"fetched": len(rows), "error": err}
                    if err:
                        Actor.log.warning(f"Source {src} warning: {err}")
                    raw_rows.extend(rows)

        score_signals(raw_rows)
        candidates = merge_cross_source(raw_rows) if merge_dupes else raw_rows
        final_rows = filter_and_sort_signals(
            candidates,
            min_score=min_score,
            sort_by=sort_by,
            max_results=max_results,
            balance_sources=balance,
        )
        mix: dict[str, int] = {}
        for r in final_rows:
            mix[str(r.get("source"))] = mix.get(str(r.get("source")), 0) + 1

        if final_rows:
            await Actor.push_data(final_rows, charged_event_name="tech-signal")

        summary = {
            "query": query,
            "sourcesQueried": sources,
            "lookbackDays": lookback_days,
            "sourceStats": source_stats,
            "rawFetchedCount": len(raw_rows),
            "crossSourceConfirmed": sum(1 for r in final_rows if r.get("alsoOn")),
            "balanceSources": balance,
            "sourceMixInOutput": mix,
            "recordsPushed": len(final_rows),
        }
        await Actor.set_value("SUMMARY", summary)
        Actor.log.info(
            f"Tech launch intel complete: raw={len(raw_rows)} pushed={len(final_rows)}"
        )
