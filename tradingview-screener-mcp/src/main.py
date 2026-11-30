"""Apify Actor: TradingView Multi-Market Technical Screener API (MCP Ready)."""
from __future__ import annotations

import asyncio
from typing import Any
import httpx
from apify import Actor

from .screener import build_scan_payload, normalize_scan_rows

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Content-Type": "application/json",
    "Origin": "https://www.tradingview.com",
    "Referer": "https://www.tradingview.com/",
}


async def main() -> None:
    async with Actor:
        inp: dict[str, Any] = await Actor.get_input() or {}
        url, payload, columns = build_scan_payload(inp)
        market = str(inp.get("market") or "america").strip().lower()

        Actor.log.info(
            f"Scanning TradingView market='{market}' preset='{inp.get('preset', 'top_gainers')}' timeframe='{inp.get('timeframe', '1D')}'"
        )

        data: dict[str, Any] | None = None
        async with httpx.AsyncClient(headers=HEADERS, timeout=httpx.Timeout(20.0, connect=8.0)) as client:
            for attempt in range(3):
                try:
                    resp = await client.post(url, json=payload)
                    if resp.status_code == 200:
                        data = resp.json()
                        break
                    if resp.status_code in (429, 500, 502, 503, 504):
                        await asyncio.sleep(1.5 * (attempt + 1))
                        continue
                    await Actor.fail(status_message=f"TradingView scanner HTTP {resp.status_code}: {resp.text[:200]}")
                    return
                except (httpx.TimeoutException, httpx.TransportError) as exc:
                    Actor.log.warning(f"Transport error ({type(exc).__name__}), attempt {attempt + 1}/3")
                    if attempt < 2:
                        await asyncio.sleep(1.2 * (attempt + 1))

        if data is None:
            await Actor.fail(status_message="Failed to reach TradingView scanner API after retries.")
            return

        timeframe = str(inp.get("timeframe") or "1D")
        symbols = [str(x).strip().upper() for x in (inp.get("symbols") or []) if str(x).strip()]
        bare = [x for x in symbols if ":" not in x]
        rows = normalize_scan_rows(
            data.get("data") or [], columns, market, timeframe=timeframe,
            wanted=(bare + [x.split(":", 1)[1] for x in symbols if ":" in x]) if bare else None,
        )
        if bare:
            seen: set[str] = set()
            unique = []
            for r in rows:  # same ticker listed on several venues: keep the primary (largest) listing
                key = str(r.get("ticker") or "").upper()
                if key not in seen:
                    seen.add(key)
                    unique.append(r)
            rows = unique
        if rows:
            await Actor.push_data(rows, charged_event_name="screened-symbol")

        await Actor.set_value(
            "SUMMARY",
            {
                "market": market,
                "preset": None if symbols else str(inp.get("preset") or "top_gainers"),
                "timeframe": timeframe,
                "symbolsRequested": symbols or None,
                "totalMatchedInUniverse": data.get("totalCount", len(rows)),
                "recordsPushed": len(rows),
            },
        )
        await Actor.set_status_message(f"{len(rows)} symbols ({market}, {timeframe})")
        Actor.log.info(
            f"TradingView scan complete: universe_matches={data.get('totalCount')}, pushed={len(rows)}"
        )
