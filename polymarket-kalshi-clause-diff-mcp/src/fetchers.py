"""Async read-only fetchers for Polymarket (Gamma + CLOB L2) and Kalshi (v1 search + CFTC v2 rules)."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx

GAMMA_BASE = "https://gamma-api.polymarket.com"
CLOB_BASE = "https://clob.polymarket.com"
KALSHI_V1_SEARCH = "https://api.elections.kalshi.com/v1/search/series"
KALSHI_V2_BASE = "https://api.elections.kalshi.com/trade-api/v2"

HEADERS = {
    "User-Agent": "PolymarketKalshiClauseDiffMCP/1.0 (+https://apify.com)",
    "Accept": "application/json",
}


def _to_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        return round(float(val), 6)
    except (TypeError, ValueError):
        return None


def _parse_json_list(val: Any) -> list[Any]:
    if isinstance(val, list):
        return val
    if isinstance(val, str):
        try:
            parsed = json.loads(val)
            return parsed if isinstance(parsed, list) else []
        except ValueError:
            return []
    return []


def normalize_polymarket_market(item: dict[str, Any], event_meta: dict[str, Any] | None = None) -> dict[str, Any]:
    outcomes = _parse_json_list(item.get("outcomes"))
    prices = _parse_json_list(item.get("outcomePrices"))
    token_ids = _parse_json_list(item.get("clobTokenIds"))

    yes_prob = None
    yes_token_id = str(token_ids[0]) if token_ids else ""
    for idx, label in enumerate(outcomes):
        if str(label).strip().lower() == "yes":
            yes_prob = _to_float(prices[idx]) if idx < len(prices) else None
            if idx < len(token_ids):
                yes_token_id = str(token_ids[idx])
            break
    if yes_prob is None and prices:
        yes_prob = _to_float(prices[0])

    ev = event_meta or (
        item.get("events")[0]
        if isinstance(item.get("events"), list) and item.get("events") and isinstance(item.get("events")[0], dict)
        else {}
    )
    slug = str(item.get("slug") or "")
    ev_slug = str(ev.get("slug") or slug)

    fee_rate = _to_float(item.get("takerBaseFee"))
    fee_schedule = item.get("feeSchedule") or ev.get("feeSchedule")
    if isinstance(fee_schedule, dict) and fee_rate is None:
        fee_rate = _to_float(fee_schedule.get("rate") or fee_schedule.get("feeRate"))
    if fee_rate is not None and fee_rate > 1:
        fee_rate = round(fee_rate / 10000.0, 6)

    best_bid = _to_float(item.get("bestBid"))
    best_ask = _to_float(item.get("bestAsk"))
    spread = round(best_ask - best_bid, 6) if (best_bid is not None and best_ask is not None and best_ask >= best_bid) else None

    return {
        "platform": "polymarket",
        "regime": "UMA_OPTIMISTIC_ORACLE",
        "marketId": str(item.get("id") or item.get("conditionId") or slug),
        "conditionId": str(item.get("conditionId") or ""),
        "yesTokenId": yes_token_id,
        "slug": slug,
        "title": str(item.get("question") or ev.get("title") or "").strip(),
        "category": str(ev.get("category") or item.get("category") or "").strip(),
        "description": str(item.get("description") or ev.get("description") or "").strip(),
        "resolutionSource": str(item.get("resolutionSource") or ev.get("resolutionSource") or "").strip(),
        "yesProbability": yes_prob,
        "yesBid": best_bid,
        "yesAsk": best_ask,
        "spread": spread,
        "volume24h": _to_float(item.get("volume24hr")) or 0.0,
        "volumeTotal": _to_float(item.get("volumeNum") if item.get("volumeNum") is not None else item.get("volume")) or 0.0,
        "liquidity": _to_float(item.get("liquidityNum") if item.get("liquidityNum") is not None else item.get("liquidity")) or 0.0,
        "endDateIso": str(item.get("endDate") or item.get("endDateIso") or ""),
        "feeRate": fee_rate,
        "feeSchedule": fee_schedule if isinstance(fee_schedule, (str, dict)) else None,
        "url": f"https://polymarket.com/event/{ev_slug}" if ev_slug else "https://polymarket.com",
    }


def normalize_kalshi_market(item: dict[str, Any], event_meta: dict[str, Any] | None = None) -> dict[str, Any]:
    ev = event_meta or {}
    ticker = str(item.get("ticker") or "")
    ev_ticker = str(item.get("event_ticker") or ev.get("event_ticker") or ticker)

    yes_bid = _to_float(item.get("yes_bid_dollars"))
    yes_ask = _to_float(item.get("yes_ask_dollars"))
    last_px = _to_float(item.get("last_price_dollars"))
    if yes_bid is None and item.get("yes_bid") is not None:
        raw_b = _to_float(item.get("yes_bid"))
        yes_bid = round(raw_b / 100.0, 4) if raw_b is not None else None
    if yes_ask is None and item.get("yes_ask") is not None:
        raw_a = _to_float(item.get("yes_ask"))
        yes_ask = round(raw_a / 100.0, 4) if raw_a is not None else None
    if last_px is None and item.get("last_price") is not None:
        raw_l = _to_float(item.get("last_price"))
        last_px = round(raw_l / 100.0, 4) if raw_l is not None else None

    if yes_bid is not None and yes_ask is not None and (yes_bid > 0 or yes_ask < 1):
        yes_prob = round((yes_bid + yes_ask) / 2.0, 4)
        spread = round(max(0.0, yes_ask - yes_bid), 4)
    else:
        yes_prob = last_px if (last_px is not None and last_px > 0) else yes_ask
        spread = None

    ev_title = str(ev.get("event_title") or ev.get("title") or "").strip()
    base_title = str(item.get("title") or ev_title or ticker).strip()
    sub = str(item.get("yes_subtitle") or item.get("yes_sub_title") or item.get("subtitle") or "").strip()
    if ev_title and ev_title.lower() not in base_title.lower() and len(base_title) < 28:
        title = f"{ev_title} — {base_title}"
    else:
        title = f"{base_title} ({sub})" if sub and sub.lower() not in base_title.lower() else base_title

    rules_primary = str(item.get("rules_primary") or "").strip()
    rules_secondary = str(item.get("rules_secondary") or "").strip()
    combined_rules = "\n".join(x for x in (rules_primary, rules_secondary) if x)

    series_ticker = str(ev.get("series_ticker") or ev_ticker.split("-")[0]).lower()
    sources = ev.get("settlement_sources") or item.get("settlement_sources") or []
    source_str = ", ".join(
        str(s.get("name") or s.get("url") or s) if isinstance(s, dict) else str(s)
        for s in (sources if isinstance(sources, list) else [])
    )

    return {
        "platform": "kalshi",
        "regime": "CFTC_DESIGNATED_CONTRACT_MARKET",
        "marketId": ticker,
        "eventTicker": ev_ticker,
        "title": title,
        "category": str(ev.get("category") or "").strip(),
        "rulesPrimary": rules_primary,
        "rulesSecondary": rules_secondary,
        "description": combined_rules,
        "resolutionSource": source_str,
        "yesProbability": yes_prob,
        "yesBid": yes_bid,
        "yesAsk": yes_ask,
        "spread": spread,
        "volume24h": _to_float(item.get("volume_24h_fp") if item.get("volume_24h_fp") is not None else item.get("volume_24h")) or 0.0,
        "volumeTotal": _to_float(item.get("volume_fp") if item.get("volume_fp") is not None else item.get("volume")) or 0.0,
        "liquidity": _to_float(item.get("liquidity_dollars") if item.get("liquidity_dollars") is not None else item.get("open_interest_fp")) or 0.0,
        "endDateIso": str(item.get("expiration_time") or item.get("close_time") or item.get("close_ts") or item.get("expected_expiration_ts") or ""),
        "url": f"https://kalshi.com/markets/{series_ticker}/{ev_ticker.lower()}",
    }


async def fetch_polymarket_markets(
    client: httpx.AsyncClient,
    topics: list[str],
    min_liquidity: float = 1000.0,
    limit_per_topic: int = 30,
) -> list[dict[str, Any]]:
    """Fetch active Polymarket contracts with full resolution descriptions."""
    seen: dict[str, dict[str, Any]] = {}

    async def _search_topic(topic: str) -> None:
        try:
            r = await client.get(
                f"{GAMMA_BASE}/public-search",
                params={"q": topic, "limit_per_type": str(min(limit_per_topic, 40))},
            )
            r.raise_for_status()
            data = r.json()
            for ev in data.get("events", []) or []:
                if ev.get("closed"):
                    continue
                for m in ev.get("markets", []) or []:
                    if m.get("closed") or not m.get("active", True):
                        continue
                    norm = normalize_polymarket_market(m, event_meta=ev)
                    if norm["liquidity"] >= min_liquidity and norm["title"]:
                        seen[norm["marketId"]] = norm
        except Exception:
            pass

    async def _fetch_top() -> None:
        try:
            r = await client.get(
                f"{GAMMA_BASE}/markets",
                params={
                    "closed": "false",
                    "active": "true",
                    "order": "volume24hr",
                    "ascending": "false",
                    "limit": "120",
                },
            )
            r.raise_for_status()
            for m in r.json() or []:
                norm = normalize_polymarket_market(m)
                if norm["liquidity"] >= min_liquidity and norm["title"]:
                    seen[norm["marketId"]] = norm
        except Exception:
            pass

    await asyncio.gather(_fetch_top(), *[_search_topic(t) for t in topics[:12]])
    return list(seen.values())


async def fetch_kalshi_markets(
    client: httpx.AsyncClient,
    topics: list[str],
    exclude_parlays: bool = True,
) -> list[dict[str, Any]]:
    """Fetch active Kalshi markets via Kalshi's official /v1/search/series index (real keyword + volume ranking)."""
    seen: dict[str, dict[str, Any]] = {}

    async def _search_one(q: str | None) -> None:
        params: dict[str, Any] = {
            "page_size": 25,
            "order_by": "querymatch" if q else "event-volume",
        }
        if q:
            params["query"] = q
        try:
            r = await client.get(KALSHI_V1_SEARCH, params=params)
            r.raise_for_status()
            data = r.json()
            for ev in data.get("current_page") or []:
                if not isinstance(ev, dict):
                    continue
                ev_ticker = str(ev.get("event_ticker") or "")
                if exclude_parlays and ev_ticker.upper().startswith("KXMVE"):
                    continue
                for m in ev.get("markets") or []:
                    if not isinstance(m, dict) or m.get("result"):
                        continue
                    m_ticker = str(m.get("ticker") or "")
                    if exclude_parlays and m_ticker.upper().startswith("KXMVE"):
                        continue
                    norm = normalize_kalshi_market(m, event_meta=ev)
                    if norm["title"]:
                        seen[norm["marketId"]] = norm
        except Exception:
            pass

    queries: list[str | None] = [None, *[t for t in topics[:10] if t]]
    await asyncio.gather(*[_search_one(q) for q in queries])
    return list(seen.values())


async def enrich_kalshi_rules(client: httpx.AsyncClient, ks_market: dict[str, Any]) -> dict[str, Any]:
    """Fetch complete CFTC rules_primary, rules_secondary & settlement_sources for a paired Kalshi ticker."""
    ticker = ks_market.get("marketId")
    if not ticker or ks_market.get("rulesPrimary"):
        return ks_market
    try:
        r = await client.get(f"{KALSHI_V2_BASE}/markets/{ticker}")
        if r.status_code == 200:
            m = (r.json() or {}).get("market") or {}
            rp = str(m.get("rules_primary") or "").strip()
            rs = str(m.get("rules_secondary") or "").strip()
            ks_market["rulesPrimary"] = rp
            ks_market["rulesSecondary"] = rs
            ks_market["description"] = "\n".join(x for x in (rp, rs) if x)
            if m.get("expiration_time"):
                ks_market["endDateIso"] = str(m["expiration_time"])
    except Exception:
        pass
    ev_ticker = ks_market.get("eventTicker")
    if ev_ticker and not ks_market.get("resolutionSource"):
        try:
            r2 = await client.get(f"{KALSHI_V2_BASE}/events/{ev_ticker}")
            if r2.status_code == 200:
                ev = (r2.json() or {}).get("event") or {}
                sources = ev.get("settlement_sources") or []
                ks_market["resolutionSource"] = ", ".join(
                    str(s.get("name") or s.get("url") or s) if isinstance(s, dict) else str(s)
                    for s in sources
                )
        except Exception:
            pass
    return ks_market


async def fetch_polymarket_clob_book(
    client: httpx.AsyncClient,
    token_id: str,
) -> dict[str, Any] | None:
    if not token_id:
        return None
    try:
        r = await client.get(f"{CLOB_BASE}/book", params={"token_id": token_id})
        r.raise_for_status()
        return r.json()
    except Exception:
        return None


def compute_clob_vwap_profile(
    book: dict[str, Any] | None,
    yes_ask_fallback: float | None,
    fee_rate: float,
    notional_tiers: tuple[float, ...] = (100.0, 1000.0, 10000.0),
) -> dict[str, Any]:
    asks_raw = (book or {}).get("asks") or []
    levels: list[tuple[float, float]] = []
    for lvl in asks_raw:
        px = _to_float(lvl.get("price"))
        sz = _to_float(lvl.get("size"))
        if px is not None and sz is not None and px > 0 and sz > 0:
            levels.append((px, sz))
    levels.sort(key=lambda x: x[0])

    top_ask = levels[0][0] if levels else yes_ask_fallback
    depth_within_2c = 0.0
    if top_ask is not None:
        for px, sz in levels:
            if px <= top_ask + 0.02 + 1e-9:
                depth_within_2c += px * sz

    tiers_out: dict[str, Any] = {}
    for usd in notional_tiers:
        rem_usd = usd
        shares_bought = 0.0
        spent = 0.0
        for px, sz in levels:
            lvl_usd = px * sz
            take_usd = min(rem_usd, lvl_usd)
            shares_bought += take_usd / px
            spent += take_usd
            rem_usd -= take_usd
            if rem_usd <= 1e-6:
                break
        if shares_bought > 0 and rem_usd <= 1e-4:
            vwap = spent / shares_bought
            slippage_pct = ((vwap - top_ask) / top_ask * 100.0) if top_ask else 0.0
            taker_fee_usd = shares_bought * fee_rate * vwap * (1.0 - vwap)
            fee_pct_of_notional = (taker_fee_usd / spent * 100.0) if spent > 0 else 0.0
            tiers_out[f"${int(usd)}"] = {
                "fillable": True,
                "vwap": round(vwap, 4),
                "slippagePct": round(slippage_pct, 2),
                "estimatedTakerFeeUsd": round(taker_fee_usd, 2),
                "takerFeePctOfNotional": round(fee_pct_of_notional, 2),
            }
        else:
            tiers_out[f"${int(usd)}"] = {
                "fillable": False,
                "filledUsd": round(spent, 2),
                "note": "Insufficient resting ask liquidity on live CLOB",
            }

    return {
        "topAsk": top_ask,
        "depthWithin2CentsUsd": round(depth_within_2c, 2),
        "appliedFeeRate": fee_rate,
        "notionalTiers": tiers_out,
    }
