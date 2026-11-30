"""Apify Actor: Polymarket, Kalshi & Manifold Odds API + Cross-Market Arbitrage Scanner (MCP Ready).

outputMode="quotes"        normalized live quotes; each quote lists the same event on the other platforms.
outputMode="discrepancies" one row per cross-platform pair, ranked by executable arbitrage edge, then by gap.
"""
from __future__ import annotations

import asyncio
import time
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
from .matching import arbitrage, match_markets

HEADERS = {
    "User-Agent": "PredictionMarketsMCP/1.1 (+https://apify.com/topaz_anemone/prediction-markets-mcp)",
    "Accept": "application/json",
}
LEG_FIELDS = (
    "platform", "marketId", "title", "yesProbability", "yesBid", "yesAsk", "spread", "volume24h",
    "volumeTotal", "liquidity", "currency", "closeTimeIso", "url",
)
DEFAULT_SCAN_TOPICS = [
    "fed", "inflation", "recession", "unemployment", "gdp", "tariff", "bitcoin", "ethereum",
    "president", "senate", "election", "trump", "ai", "openai", "spacex", "oscars",
]
STANDARD_CAVEAT = (
    "Automated title matching: confirm both markets use the same resolution source, deadline, threshold and "
    "settlement rules (and check fees, limits and liquidity) before trading."
)


def _f(val: Any, default: float) -> float:
    try:
        return float(val)
    except (TypeError, ValueError):
        return default


def build_pair_rows(rows: list[dict[str, Any]], pairs: list[dict[str, Any]], *, min_gap: float) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for p in pairs:
        a, b = rows[p["a"]], rows[p["b"]]
        if a.get("yesProbability") is None or b.get("yesProbability") is None:
            continue
        arb = arbitrage(a, b)
        gap = arb.get("probabilityGap") or 0.0
        notes = list(p.get("notes") or [])
        confidence = "high" if p["matchScore"] >= 0.8 and not notes else "medium"
        real_money = bool(a.get("isRealMoney")) and bool(b.get("isRealMoney"))
        net = arb.get("netEdgeEstimate")
        is_arb = bool(real_money and confidence == "high" and isinstance(net, (int, float)) and net > 0)
        if gap < min_gap and not is_arb:
            continue
        if not real_money:
            notes.append("one leg is play money (Manifold MANA); treat the gap as a sentiment signal, not an arbitrage")
        out.append({
            "pairId": f"{a['platform']}:{a['marketId']}|{b['platform']}:{b['marketId']}",
            "title": a.get("title"),
            "matchScore": p["matchScore"],
            "confidence": confidence,
            "probabilityGap": round(gap, 4),
            "isArbitrage": is_arb,
            "grossEdge": arb.get("grossEdge"),
            "netEdgeEstimate": net,
            "strategy": arb.get("strategy") if real_money else None,
            "totalCostPerPair": arb.get("totalCostPerPair"),
            "caveats": notes + [STANDARD_CAVEAT],
            "legA": {k: a.get(k) for k in LEG_FIELDS},
            "legB": {k: b.get(k) for k in LEG_FIELDS},
        })
    # Arbitrage first (by net edge), then other high-confidence pairs (by gap), then related markets by match score
    # so that large gaps caused by imperfect matches never crowd out verified same-event pairs.
    def rank(r: dict[str, Any]) -> tuple:
        if r["isArbitrage"]:
            return (2, r["netEdgeEstimate"] or 0.0, r["probabilityGap"])
        if r["confidence"] == "high":
            return (1, r["probabilityGap"], r["matchScore"])
        return (0, r["matchScore"], r["probabilityGap"])

    out.sort(key=rank, reverse=True)
    return out


def attach_cross_platform(rows: list[dict[str, Any]], pairs: list[dict[str, Any]]) -> None:
    links: dict[int, list[dict[str, Any]]] = {}
    for p in pairs:
        for me, other in ((p["a"], p["b"]), (p["b"], p["a"])):
            o = rows[other]
            links.setdefault(me, []).append({
                "platform": o.get("platform"),
                "marketId": o.get("marketId"),
                "title": o.get("title"),
                "yesProbability": o.get("yesProbability"),
                "matchScore": p["matchScore"],
                "url": o.get("url"),
            })
    for i, r in enumerate(rows):
        matches = links.get(i, [])
        r["crossPlatform"] = matches
        probs = [m["yesProbability"] for m in matches if isinstance(m.get("yesProbability"), (int, float))]
        mine = r.get("yesProbability")
        r["maxProbabilityGap"] = (
            round(max(abs(mine - x) for x in probs), 4) if probs and isinstance(mine, (int, float)) else None
        )


async def main() -> None:
    async with Actor:
        t0 = time.monotonic()
        inp: dict[str, Any] = await Actor.get_input() or {}
        query = str(inp.get("query") or "").strip()
        raw_platforms = inp.get("platforms") or list(VALID_PLATFORMS)
        platforms = list(dict.fromkeys(
            str(p).strip().lower() for p in raw_platforms if str(p).strip().lower() in VALID_PLATFORMS
        )) or list(VALID_PLATFORMS)
        output_mode = str(inp.get("outputMode") or "quotes").strip().lower()
        if output_mode not in ("quotes", "discrepancies"):
            output_mode = "quotes"
        match_enabled = bool(inp.get("matchAcrossPlatforms", True)) or output_mode == "discrepancies"
        min_volume = max(0.0, _f(inp.get("minVolumeUsd"), 0.0))
        min_liquidity = max(0.0, _f(inp.get("minLiquidityUsd"), 0.0))
        exclude_parlays = bool(inp.get("excludeParlays", True))
        sort_by = str(inp.get("sortBy") or "volume_24h").strip().lower()
        max_results = max(1, min(int(_f(inp.get("maxResults"), 30)), 200))
        min_match = max(0.5, min(_f(inp.get("minMatchScore"), 0.6), 1.0))
        min_gap = max(0.0, min(_f(inp.get("minProbabilityGap"), 0.02 if output_mode == "discrepancies" else 0.0), 1.0))

        per_platform = max(60 if match_enabled else 15, min(max_results * 3, 200))
        Actor.log.info(
            f"Querying platforms={platforms} query={query!r} mode={output_mode} maxResults={max_results}"
        )

        # A market-wide discrepancy scan needs overlapping candidate pools, so without a query we search a set of
        # high-liquidity seed topics on every platform instead of each platform's unrelated "top" list.
        topics = [query] if query or output_mode != "discrepancies" else [
            str(t).strip() for t in (inp.get("scanTopics") or DEFAULT_SCAN_TOPICS) if str(t).strip()
        ][:30]
        platform_stats: dict[str, Any] = {p: {"fetched": 0, "error": None} for p in platforms}
        raw_rows: list[dict[str, Any]] = []
        sem = asyncio.Semaphore(8)
        async with httpx.AsyncClient(
            headers=HEADERS, timeout=httpx.Timeout(20.0, connect=10.0), follow_redirects=True
        ) as client:

            async def one(plat: str, q: str):
                async with sem:
                    if plat == "polymarket":
                        coro = fetch_polymarket(client, query=q, limit=per_platform)
                    elif plat == "kalshi":
                        coro = fetch_kalshi(client, query=q, limit=per_platform, exclude_parlays=exclude_parlays)
                    else:
                        coro = fetch_manifold(client, query=q, limit=min(per_platform, 100))
                    return plat, await asyncio.wait_for(coro, timeout=18.0)

            jobs = [one(p, q) for q in topics for p in platforms]
            results = await asyncio.gather(*jobs, return_exceptions=True)
        for (plat, _q), outcome in zip([(p, q) for q in topics for p in platforms], results):
            if isinstance(outcome, BaseException):
                platform_stats[plat]["error"] = type(outcome).__name__
                Actor.log.warning(f"Platform {plat} raised {type(outcome).__name__}")
                continue
            _plat, (rows, err) = outcome
            platform_stats[plat]["fetched"] += len(rows)
            if err:
                platform_stats[plat]["error"] = err
                Actor.log.warning(f"Platform {plat} warning: {err}")
            raw_rows.extend(rows)

        # Filter (query, volume, liquidity) on the whole pool first so matching sees every candidate.
        pool = filter_and_sort_markets(
            raw_rows, query=query, min_volume=min_volume, min_liquidity=min_liquidity,
            sort_by=sort_by, max_results=100000,
        )
        pairs = match_markets(pool, min_score=min_match) if match_enabled and len(platforms) > 1 else []

        if output_mode == "discrepancies":
            output = build_pair_rows(pool, pairs, min_gap=min_gap)[:max_results]
        else:
            if match_enabled:
                attach_cross_platform(pool, pairs)
            output = pool[:max_results]

        pushed = 0
        if output:
            res = await Actor.push_data(output, charged_event_name="market-quote")
            pushed = len(output)
            if res is not None and getattr(res, "event_charge_limit_reached", False):
                pushed = int(getattr(res, "charged_count", pushed) or pushed)
                Actor.log.warning("Maximum cost per run reached; output truncated to the charged items.")

        arbs = sum(1 for r in output if r.get("isArbitrage")) if output_mode == "discrepancies" else None
        summary = {
            "query": query,
            "scanTopics": topics if not query and output_mode == "discrepancies" else None,
            "outputMode": output_mode,
            "platformsQueried": platforms,
            "platformStats": platform_stats,
            "rawFetchedCount": len(raw_rows),
            "afterFiltersCount": len(pool),
            "crossPlatformPairs": len(pairs),
            "arbitrageCandidates": arbs,
            "recordsPushed": pushed,
            "elapsedMs": int((time.monotonic() - t0) * 1000),
        }
        await Actor.set_value("SUMMARY", summary)
        if output_mode == "discrepancies":
            await Actor.set_status_message(f"{pushed} cross-platform pairs ({arbs} arbitrage candidates) from {len(pool)} markets")
        else:
            await Actor.set_status_message(f"{pushed} quotes; {len(pairs)} cross-platform matches found")
        Actor.log.info(f"Prediction markets done: raw={len(raw_rows)} pool={len(pool)} pairs={len(pairs)} pushed={pushed}")
