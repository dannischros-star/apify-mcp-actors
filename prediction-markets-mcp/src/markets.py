"""Parsers, normalizers, and async fetchers for Prediction Markets MCP (Polymarket, Kalshi, Manifold)."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import json
from typing import Any

import httpx

VALID_PLATFORMS = ("polymarket", "kalshi", "manifold")


def _to_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        f = float(val)
        return round(f, 6)
    except (TypeError, ValueError):
        return None


def _parse_json_list(val: Any) -> list[Any]:
    if isinstance(val, list):
        return val
    if isinstance(val, str):
        try:
            parsed = json.loads(val)
            if isinstance(parsed, list):
                return parsed
        except ValueError:
            return []
    return []


def _ms_to_iso(ms: Any) -> str | None:
    if not isinstance(ms, (int, float)) or isinstance(ms, bool) or ms <= 0:
        return None
    try:
        return datetime.fromtimestamp(ms / 1000.0, tz=timezone.utc).isoformat().replace("+00:00", "Z")
    except (OverflowError, OSError, ValueError):
        return None


def _matches_query(text: str, query: str) -> bool:
    if not query:
        return True
    tokens = [t for t in query.lower().split() if t]
    hay = (text or "").lower()
    return all(tok in hay for tok in tokens)


def parse_polymarket_market(item: dict[str, Any], event_override: dict[str, Any] | None = None) -> dict[str, Any]:
    outcomes_raw = _parse_json_list(item.get("outcomes"))
    prices_raw = _parse_json_list(item.get("outcomePrices"))
    outcomes = []
    yes_prob = None
    no_prob = None
    for idx, label in enumerate(outcomes_raw):
        prob = _to_float(prices_raw[idx]) if idx < len(prices_raw) else None
        outcomes.append({"label": str(label), "probability": prob})
        low = str(label).strip().lower()
        if low == "yes":
            yes_prob = prob
        elif low == "no":
            no_prob = prob
    if yes_prob is None and outcomes:
        yes_prob = outcomes[0]["probability"]
    if no_prob is None and yes_prob is not None and len(outcomes) == 2:
        no_prob = round(max(0.0, min(1.0, 1.0 - yes_prob)), 6)

    best_bid = _to_float(item.get("bestBid"))
    best_ask = _to_float(item.get("bestAsk"))
    spread = _to_float(item.get("spread"))
    if spread is None and best_bid is not None and best_ask is not None and best_ask >= best_bid:
        spread = round(best_ask - best_bid, 6)

    events = item.get("events") or ([] if event_override is None else [event_override])
    ev = event_override or (events[0] if isinstance(events, list) and events and isinstance(events[0], dict) else {})
    slug = str(item.get("slug") or "")
    ev_slug = str(ev.get("slug") or slug)
    url = f"https://polymarket.com/event/{ev_slug}" if ev_slug else "https://polymarket.com"

    return {
        "platform": "polymarket",
        "currency": "USD",
        "isRealMoney": True,
        "marketId": str(item.get("id") or item.get("conditionId") or slug),
        "tickerOrSlug": slug or str(item.get("id") or ""),
        "title": str(item.get("question") or ev.get("title") or "").strip(),
        "category": ev.get("category") or ev.get("seriesColor") or None,
        "yesProbability": yes_prob,
        "noProbability": no_prob,
        "yesBid": best_bid,
        "yesAsk": best_ask,
        "spread": spread,
        "oneDayChange": _to_float(item.get("oneDayPriceChange")),
        "volumeTotal": _to_float(item.get("volumeNum") if item.get("volumeNum") is not None else item.get("volume")),
        "volume24h": _to_float(item.get("volume24hr")),
        "liquidity": _to_float(item.get("liquidityNum") if item.get("liquidityNum") is not None else item.get("liquidity")),
        "closeTimeIso": item.get("endDate") or item.get("endDateIso"),
        "status": "closed" if item.get("closed") else ("active" if item.get("active", True) else "inactive"),
        "outcomes": outcomes,
        "url": url,
    }


def parse_kalshi_market(item: dict[str, Any], event_meta: dict[str, Any] | None = None) -> dict[str, Any]:
    ev = event_meta or {}
    ticker = str(item.get("ticker") or "")
    ev_ticker = str(item.get("event_ticker") or ev.get("event_ticker") or ticker)
    yes_bid = _to_float(item.get("yes_bid_dollars"))
    yes_ask = _to_float(item.get("yes_ask_dollars"))
    last_px = _to_float(item.get("last_price_dollars"))
    prev_px = _to_float(item.get("previous_price_dollars"))

    # Legacy cent-based fallback if *_dollars is missing
    if yes_bid is None and item.get("yes_bid") is not None:
        raw_b = _to_float(item.get("yes_bid"))
        yes_bid = round(raw_b / 100.0, 4) if raw_b is not None else None
    if yes_ask is None and item.get("yes_ask") is not None:
        raw_a = _to_float(item.get("yes_ask"))
        yes_ask = round(raw_a / 100.0, 4) if raw_a is not None else None
    if last_px is None and item.get("last_price") is not None:
        raw_l = _to_float(item.get("last_price"))
        last_px = round(raw_l / 100.0, 4) if raw_l is not None else None

    if yes_bid is not None and yes_ask is not None and yes_ask > 0 and (yes_bid > 0 or yes_ask < 1):
        yes_prob = round((yes_bid + yes_ask) / 2.0, 4)
        spread = round(max(0.0, yes_ask - yes_bid), 4)
    else:
        yes_prob = last_px if (last_px is not None and last_px > 0) else yes_ask
        spread = round(max(0.0, yes_ask - yes_bid), 4) if (yes_bid is not None and yes_ask is not None) else None

    no_prob = round(max(0.0, min(1.0, 1.0 - yes_prob)), 4) if yes_prob is not None else None
    one_day = round(last_px - prev_px, 4) if (last_px is not None and prev_px is not None and prev_px > 0) else None

    vol_total = _to_float(item.get("volume_fp") if item.get("volume_fp") is not None else item.get("volume"))
    vol_24h = _to_float(item.get("volume_24h_fp") if item.get("volume_24h_fp") is not None else item.get("volume_24h"))
    liq = _to_float(item.get("liquidity_dollars") if item.get("liquidity_dollars") is not None else item.get("open_interest_fp"))

    base_title = str(item.get("title") or ev.get("title") or ticker).strip()
    sub = str(item.get("yes_sub_title") or item.get("subtitle") or "").strip()
    title = f"{base_title} ({sub})" if sub and sub.lower() not in base_title.lower() else base_title
    series_ticker = str(ev.get("series_ticker") or ev_ticker.split("-")[0]).lower()
    url = f"https://kalshi.com/markets/{series_ticker}/{ev_ticker.lower()}"

    return {
        "platform": "kalshi",
        "currency": "USD",
        "isRealMoney": True,
        "marketId": ticker,
        "tickerOrSlug": ticker,
        "title": title,
        "category": ev.get("category"),
        "yesProbability": yes_prob,
        "noProbability": no_prob,
        "yesBid": yes_bid,
        "yesAsk": yes_ask,
        "spread": spread,
        "oneDayChange": one_day,
        "volumeTotal": vol_total,
        "volume24h": vol_24h,
        "liquidity": liq,
        "closeTimeIso": item.get("close_time") or item.get("expected_expiration_time"),
        "status": str(item.get("status") or "open"),
        "outcomes": [
            {"label": "Yes", "probability": yes_prob},
            {"label": "No", "probability": no_prob},
        ],
        "url": url,
    }


def parse_manifold_market(item: dict[str, Any]) -> dict[str, Any]:
    prob = _to_float(item.get("probability"))
    no_prob = round(max(0.0, min(1.0, 1.0 - prob)), 6) if prob is not None else None
    slug = str(item.get("slug") or item.get("id") or "")
    url = str(item.get("url") or (f"https://manifold.markets/{item.get('creatorUsername', 'market')}/{slug}"))
    outcomes = (
        [{"label": "Yes", "probability": prob}, {"label": "No", "probability": no_prob}]
        if prob is not None
        else []
    )
    return {
        "platform": "manifold",
        "currency": "MANA",
        "isRealMoney": False,
        "marketId": str(item.get("id") or slug),
        "tickerOrSlug": slug,
        "title": str(item.get("question") or "").strip(),
        "category": item.get("outcomeType"),
        "yesProbability": prob,
        "noProbability": no_prob,
        "yesBid": None,
        "yesAsk": None,
        "spread": None,
        "oneDayChange": None,
        "volumeTotal": _to_float(item.get("volume")),
        "volume24h": _to_float(item.get("volume24Hours")),
        "liquidity": _to_float(item.get("totalLiquidity")),
        "closeTimeIso": _ms_to_iso(item.get("closeTime")),
        "status": "resolved" if item.get("isResolved") else "active",
        "outcomes": outcomes,
        "url": url,
    }


def filter_and_sort_markets(
    rows: list[dict[str, Any]],
    *,
    query: str = "",
    min_volume: float = 0.0,
    min_liquidity: float = 0.0,
    sort_by: str = "volume_24h",
    max_results: int = 30,
) -> list[dict[str, Any]]:
    seen: set[tuple[str, str]] = set()
    filtered: list[dict[str, Any]] = []
    for r in rows:
        key = (str(r.get("platform")), str(r.get("marketId")))
        if key in seen or not r.get("title"):
            continue
        seen.add(key)
        if query and not _matches_query(f"{r.get('title', '')} {r.get('tickerOrSlug', '')} {r.get('category') or ''}", query):
            continue
        vol = r.get("volumeTotal") or 0.0
        liq = r.get("liquidity") or 0.0
        if min_volume > 0 and vol < min_volume:
            continue
        if min_liquidity > 0 and liq < min_liquidity:
            continue
        filtered.append(r)

    if sort_by == "volume_total":
        filtered.sort(key=lambda r: (r.get("volumeTotal") or 0.0, r.get("volume24h") or 0.0), reverse=True)
    elif sort_by == "liquidity":
        filtered.sort(key=lambda r: (r.get("liquidity") or 0.0, r.get("volume24h") or 0.0), reverse=True)
    elif sort_by == "closing_soon":
        filtered.sort(key=lambda r: r.get("closeTimeIso") or "9999-12-31T23:59:59Z")
    else:
        filtered.sort(key=lambda r: (r.get("volume24h") or 0.0, r.get("volumeTotal") or 0.0), reverse=True)
    return filtered[:max_results]


async def _get_with_retries(
    client: httpx.AsyncClient,
    url: str,
    *,
    params: dict[str, Any] | None = None,
    retries: int = 3,
) -> httpx.Response | None:
    for attempt in range(retries):
        try:
            resp = await client.get(url, params=params)
            if resp.status_code == 200:
                return resp
            if resp.status_code in (429, 500, 502, 503, 504) and attempt < retries - 1:
                await asyncio.sleep(1.2 * (attempt + 1))
                continue
            return resp
        except (httpx.TimeoutException, httpx.TransportError):
            if attempt < retries - 1:
                await asyncio.sleep(1.0 * (attempt + 1))
    return None


async def fetch_polymarket(
    client: httpx.AsyncClient, *, query: str, limit: int
) -> tuple[list[dict[str, Any]], str | None]:
    records: list[dict[str, Any]] = []
    if query:
        resp = await _get_with_retries(
            client,
            "https://gamma-api.polymarket.com/public-search",
            params={"q": query, "limit_per_type": min(max(limit, 15), 50)},
        )
        if resp is not None and resp.status_code == 200:
            data = resp.json()
            for ev in data.get("events") or []:
                if not isinstance(ev, dict) or ev.get("closed"):
                    continue
                for m in ev.get("markets") or []:
                    if isinstance(m, dict) and not m.get("closed"):
                        records.append(parse_polymarket_market(m, event_override=ev))
            if records:
                return records, None

    fetch_n = min(max(limit * 3 if query else limit, 30), 200)
    resp = await _get_with_retries(
        client,
        "https://gamma-api.polymarket.com/markets",
        params={"closed": "false", "active": "true", "order": "volume24hr", "ascending": "false", "limit": fetch_n},
    )
    if resp is None:
        return [], "network_error"
    if resp.status_code != 200:
        return [], f"http_{resp.status_code}"
    items = resp.json()
    if not isinstance(items, list):
        return [], "unexpected_payload"
    return [parse_polymarket_market(it) for it in items if isinstance(it, dict)], None


def parse_kalshi_search_market(m: dict[str, Any], ev: dict[str, Any]) -> dict[str, Any]:
    """Normalize a market embedded in Kalshi's /v1/search/series results (same shape as parse_kalshi_market)."""
    item = dict(m)
    item.setdefault("event_ticker", ev.get("event_ticker"))
    item["close_time"] = m.get("close_ts") or m.get("expected_expiration_ts")
    item["previous_price_dollars"] = m.get("previous_price_dollars")
    base_title = str(m.get("title") or "").strip()
    meta = {
        "event_ticker": ev.get("event_ticker"),
        "series_ticker": ev.get("series_ticker"),
        "category": ev.get("category"),
        "title": ev.get("event_title"),
    }
    rec = parse_kalshi_market(item, event_meta=meta)
    sub = str(m.get("yes_subtitle") or "").strip()
    if base_title:
        rec["title"] = f"{base_title} ({sub})" if sub and sub.lower() not in base_title.lower() else base_title
    rec["eventTitle"] = ev.get("event_title")
    rec["status"] = "active" if not m.get("result") else "settled"
    return rec


async def fetch_kalshi(
    client: httpx.AsyncClient, *, query: str, limit: int, exclude_parlays: bool
) -> tuple[list[dict[str, Any]], str | None]:
    """Kalshi's own search index (the one kalshi.com uses): real keyword search with embedded live quotes.

    Without a query the biggest events by total volume are returned (presidential race, Fed, CPI, ...).
    """
    params: dict[str, Any] = {"page_size": 25, "order_by": "querymatch" if query else "event-volume"}
    if query:
        params["query"] = query
    out: list[dict[str, Any]] = []
    cursor: str | None = None
    for _page in range(3):
        if cursor:
            params["cursor"] = cursor
        resp = await _get_with_retries(client, "https://api.elections.kalshi.com/v1/search/series", params=params)
        if resp is None:
            return out, ("network_error" if not out else None)
        if resp.status_code != 200:
            return out, (f"http_{resp.status_code}" if not out else None)
        data = resp.json()
        for ev in data.get("current_page") or []:
            if not isinstance(ev, dict):
                continue
            ev_ticker = str(ev.get("event_ticker") or "")
            if exclude_parlays and ev_ticker.upper().startswith("KXMVE"):
                continue
            for m in ev.get("markets") or []:
                if not isinstance(m, dict) or m.get("result"):
                    continue
                if exclude_parlays and str(m.get("ticker") or "").upper().startswith("KXMVE"):
                    continue
                out.append(parse_kalshi_search_market(m, ev))
        cursor = data.get("next_cursor")
        if not cursor or len(out) >= limit * 2:
            break
    return out, None


async def fetch_manifold(
    client: httpx.AsyncClient, *, query: str, limit: int
) -> tuple[list[dict[str, Any]], str | None]:
    params: dict[str, Any] = {
        "term": query,
        "filter": "open",
        "sort": "liquidity",
        "limit": min(max(limit, 20), 100),
    }
    resp = await _get_with_retries(
        client, "https://api.manifold.markets/v0/search-markets", params=params
    )
    if resp is None:
        return [], "network_error"
    if resp.status_code != 200:
        return [], f"http_{resp.status_code}"
    items = resp.json()
    if not isinstance(items, list):
        return [], "unexpected_payload"
    return [parse_manifold_market(it) for it in items if isinstance(it, dict)], None
