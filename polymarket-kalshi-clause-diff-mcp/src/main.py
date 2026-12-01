"""Apify Actor entry point: Polymarket (UMA) vs Kalshi (CFTC) Resolution Clause-Diff & UMA Risk API."""

from __future__ import annotations

import asyncio
import time
from typing import Any

import httpx
from apify import Actor

from .clause_diff import (
    READ_ONLY_DISCLAIMER,
    audit_uma_and_fineprint,
    diff_polymarket_vs_kalshi_clauses,
    infer_polymarket_fee_rate,
    pair_polymarket_and_kalshi,
)
from .fetchers import (
    HEADERS,
    compute_clob_vwap_profile,
    enrich_kalshi_rules,
    fetch_kalshi_markets,
    fetch_polymarket_clob_book,
    fetch_polymarket_markets,
)

DEFAULT_TOPICS = [
    "fed",
    "tariff",
    "inflation",
    "recession",
    "shutdown",
    "bitcoin",
    "fda",
    "election",
    "bankruptcy",
]


async def run_clause_diff_pipeline(inp: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Execute read-only Polymarket & Kalshi ingestion, pairing, clause-diff, and CLOB VWAP audit."""
    started = time.monotonic()
    mode = str(inp.get("mode") or "cross_venue_diff")
    query = str(inp.get("query") or "").strip()
    scan_topics = inp.get("scanTopics") or DEFAULT_TOPICS
    topics = [query] if query else [str(t) for t in scan_topics if str(t).strip()]
    max_results = max(1, min(100, int(inp.get("maxResults") or 25)))
    min_match = float(inp.get("minMatchScore") or 0.45)
    min_liq = float(inp.get("minLiquidityUsd") or 1000.0)
    include_clob = bool(inp.get("includeClobVwap", True))
    exclude_parlays = bool(inp.get("excludeKalshiParlays", True))

    async with httpx.AsyncClient(timeout=25.0, follow_redirects=True, headers=HEADERS) as client:
        if mode == "polymarket_uma_audit":
            pm_markets = await fetch_polymarket_markets(client, topics=topics, min_liquidity=min_liq)
            ks_markets: list[dict[str, Any]] = []
        else:
            pm_markets, ks_markets = await asyncio.gather(
                fetch_polymarket_markets(client, topics=topics, min_liquidity=min_liq),
                fetch_kalshi_markets(client, topics=topics, exclude_parlays=exclude_parlays),
            )

        rows: list[dict[str, Any]] = []
        if mode == "cross_venue_diff":
            pairs = pair_polymarket_and_kalshi(pm_markets, ks_markets, min_match_score=min_match)[:max_results]
            # Concurrently enrich paired Kalshi contracts with full CFTC rules_primary + live Polymarket CLOB books
            enriched_ks_task = asyncio.gather(*[enrich_kalshi_rules(client, ks) for _, ks, _ in pairs]) if pairs else asyncio.sleep(0, result=[])
            books_task = (
                asyncio.gather(*[fetch_polymarket_clob_book(client, pm.get("yesTokenId", "")) for pm, _, _ in pairs])
                if include_clob and pairs
                else asyncio.sleep(0, result=[None] * len(pairs))
            )
            enriched_ks_list, books = await asyncio.gather(enriched_ks_task, books_task)
            for (pm, _, score), ks_full, book in zip(pairs, enriched_ks_list, books):
                fee_rate = infer_polymarket_fee_rate(pm)
                clob_prof = compute_clob_vwap_profile(book, pm.get("yesAsk"), fee_rate) if include_clob else {}
                rows.append(diff_polymarket_vs_kalshi_clauses(pm, ks_full, score, clob_profile=clob_prof))
            rows.sort(key=lambda r: (r["umaDisputeRiskScore"], r["clauseDiffCount"], r["matchScore"]), reverse=True)
        else:
            # Single-venue deep fine-print & UMA dispute risk scan
            ranked_pm = sorted(pm_markets, key=lambda m: (len(m.get("description", "")), m.get("volume24h", 0.0)), reverse=True)[:max_results]
            books = (
                await asyncio.gather(
                    *[fetch_polymarket_clob_book(client, pm.get("yesTokenId", "")) for pm in ranked_pm]
                )
                if include_clob and ranked_pm
                else [None] * len(ranked_pm)
            )
            for pm, book in zip(ranked_pm, books):
                uma_score, uma_tier, traps = audit_uma_and_fineprint(pm)
                fee_rate = infer_polymarket_fee_rate(pm)
                clob_prof = compute_clob_vwap_profile(book, pm.get("yesAsk"), fee_rate) if include_clob else {}
                rows.append({
                    "auditId": f"pm:{pm['marketId']}",
                    "mode": "polymarket_uma_audit",
                    "eventTitle": pm["title"],
                    "matchScore": 1.0,
                    "clauseCompatibility": "SINGLE_VENUE_UMA_AUDIT",
                    "umaDisputeRiskScore": uma_score,
                    "umaRiskTier": uma_tier,
                    "probabilityGap": None,
                    "clauseDiffCount": len(traps),
                    "clauseDiffFlags": [],
                    "headlineVsFineprintTraps": traps,
                    "fillableClobEdge": clob_prof,
                    "polymarket": {
                        "marketId": pm["marketId"],
                        "title": pm["title"],
                        "yesProbability": pm.get("yesProbability"),
                        "yesBid": pm.get("yesBid"),
                        "yesAsk": pm.get("yesAsk"),
                        "liquidity": pm.get("liquidity"),
                        "volume24h": pm.get("volume24h"),
                        "endDateIso": pm.get("endDateIso"),
                        "resolutionSource": pm.get("resolutionSource"),
                        "descriptionLength": len(pm.get("description") or ""),
                        "descriptionSnippet": (pm.get("description") or "")[:600],
                        "url": pm.get("url"),
                    },
                    "kalshi": None,
                    "disclaimer": READ_ONLY_DISCLAIMER,
                })
            rows.sort(key=lambda r: (r["umaDisputeRiskScore"], r["clauseDiffCount"]), reverse=True)

    summary = {
        "mode": mode,
        "topics": topics,
        "polymarketCandidatesFetched": len(pm_markets),
        "kalshiCandidatesFetched": len(ks_markets),
        "auditsReturned": len(rows),
        "trapMismatchesFound": sum(1 for r in rows if r["clauseCompatibility"] == "TRAP_CLAUSE_MISMATCH"),
        "highOrCriticalUmaRisk": sum(1 for r in rows if r["umaRiskTier"] in ("HIGH", "CRITICAL")),
        "elapsedSeconds": round(time.monotonic() - started, 2),
        "disclaimer": READ_ONLY_DISCLAIMER,
    }
    return rows, summary


async def main() -> None:
    async with Actor:
        inp: dict[str, Any] = await Actor.get_input() or {}
        rows, summary = await run_clause_diff_pipeline(inp)

        for row in rows:
            await Actor.push_data(row)
            try:
                await Actor.charge(event_name="clause-diff-audit", count=1)
            except Exception:
                # Local runs outside Apify PPE platform skip charging gracefully
                pass

        await Actor.set_value("SUMMARY", summary)
        Actor.log.info(f"Completed clause-diff audit: {summary}")
