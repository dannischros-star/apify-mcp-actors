"""Pure TradingView Scanner query builder and response normalizer."""
from __future__ import annotations

from typing import Any

VALID_MARKETS = {"america", "crypto", "forex", "china", "hongkong", "japan", "uk", "germany", "india"}

STOCK_COLUMNS = [
    "name",
    "description",
    "exchange",
    "close",
    "change",
    "change_abs",
    "volume",
    "relative_volume_10d_calc",
    "market_cap_basic",
    "price_earnings_ttm",
    "RSI",
    "MACD.macd",
    "MACD.signal",
    "SMA20",
    "SMA50",
    "SMA200",
    "ADX",
    "Recommend.All",
    "Perf.W",
    "Perf.1M",
    "Perf.YTD",
    "sector",
]

CRYPTO_FOREX_COLUMNS = [
    "name",
    "description",
    "exchange",
    "close",
    "change",
    "change_abs",
    "volume",
    "relative_volume_10d_calc",
    "market_cap_calc",
    "RSI",
    "MACD.macd",
    "MACD.signal",
    "SMA20",
    "SMA50",
    "SMA200",
    "ADX",
    "Recommend.All",
    "Perf.W",
    "Perf.1M",
    "Perf.YTD",
]


def rating_label(score: float | None) -> str:
    if score is None:
        return "UNKNOWN"
    if score >= 0.5:
        return "STRONG_BUY"
    if score >= 0.1:
        return "BUY"
    if score <= -0.5:
        return "STRONG_SELL"
    if score <= -0.1:
        return "SELL"
    return "NEUTRAL"


def _round(v: Any, digits: int = 4) -> float | None:
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return round(float(v), digits)
    return None


def build_scan_payload(inp: dict[str, Any]) -> tuple[str, dict[str, Any], list[str]]:
    """Build (endpoint_url, request_json, columns) from validated Actor input."""
    market = str(inp.get("market") or "america").strip().lower()
    if market not in VALID_MARKETS:
        market = "america"

    is_stock = market not in ("crypto", "forex")
    columns = list(STOCK_COLUMNS if is_stock else CRYPTO_FOREX_COLUMNS)
    max_results = max(1, min(500, int(inp.get("maxResults", 15))))
    raw_symbols = [str(s).strip().upper() for s in (inp.get("symbols") or []) if str(s).strip()]

    if raw_symbols:
        payload: dict[str, Any] = {
            "symbols": {"tickers": raw_symbols[:max_results], "query": {"types": []}},
            "columns": columns,
            "options": {"lang": "en"},
        }
        return f"https://scanner.tradingview.com/{market}/scan", payload, columns

    preset = str(inp.get("preset") or "top_gainers").strip().lower()
    filters: list[dict[str, Any]] = []
    sort_by = str(inp.get("sortBy") or "change").strip()
    sort_order = str(inp.get("sortOrder") or "desc").strip().lower()
    if sort_order not in ("asc", "desc"):
        sort_order = "desc"

    # Prevent illiquid OTC/zero-volume junk in presets
    if is_stock and preset != "custom":
        filters.append({"left": "type", "operation": "in_range", "right": ["stock", "dr"]})
        if inp.get("minVolume") is None:
            filters.append({"left": "volume", "operation": "greater", "right": 500_000})
        if inp.get("minPrice") is None:
            filters.append({"left": "close", "operation": "greater", "right": 2})
    elif market == "crypto" and preset != "custom" and not inp.get("exchange"):
        filters.append({"left": "exchange", "operation": "in_range", "right": ["BINANCE", "COINBASE", "BYBIT", "OKX"]})
        if inp.get("minVolume") is None:
            filters.append({"left": "volume", "operation": "greater", "right": 100_000})

    if preset == "top_gainers":
        filters.append({"left": "change", "operation": "greater", "right": 0})
        if not inp.get("sortBy"):
            sort_by, sort_order = "change", "desc"
    elif preset == "top_losers":
        filters.append({"left": "change", "operation": "less", "right": 0})
        if not inp.get("sortBy"):
            sort_by, sort_order = "change", "asc"
    elif preset == "unusual_volume":
        filters.append({"left": "relative_volume_10d_calc", "operation": "greater", "right": 2.0})
        if not inp.get("sortBy"):
            sort_by, sort_order = "relative_volume_10d_calc", "desc"
    elif preset == "oversold_rsi":
        filters.append({"left": "RSI", "operation": "in_range", "right": [1, 30]})
        if not inp.get("sortBy"):
            sort_by, sort_order = "RSI", "asc"
    elif preset == "overbought_rsi":
        filters.append({"left": "RSI", "operation": "in_range", "right": [70, 99]})
        if not inp.get("sortBy"):
            sort_by, sort_order = "RSI", "desc"
    elif preset == "value_large_cap" and is_stock:
        filters.append({"left": "market_cap_basic", "operation": "greater", "right": 10_000_000_000})
        filters.append({"left": "price_earnings_ttm", "operation": "in_range", "right": [0.1, 20]})
        if not inp.get("sortBy"):
            sort_by, sort_order = "market_cap_basic", "desc"
    elif preset == "strong_buy_momentum":
        filters.append({"left": "Recommend.All", "operation": "greater", "right": 0.5})
        if not inp.get("sortBy"):
            sort_by, sort_order = "Recommend.All", "desc"

    # Explicit user filters
    if inp.get("exchange"):
        filters.append({"left": "exchange", "operation": "equal", "right": str(inp["exchange"]).strip().upper()})
    if is_stock and inp.get("sector"):
        filters.append({"left": "sector", "operation": "equal", "right": str(inp["sector"]).strip()})
    mcap_col = "market_cap_basic" if is_stock else "market_cap_calc"
    if inp.get("minMarketCapUsd") is not None and float(inp["minMarketCapUsd"]) > 0:
        filters.append({"left": mcap_col, "operation": "greater", "right": float(inp["minMarketCapUsd"])})
    if inp.get("minVolume") is not None and float(inp["minVolume"]) > 0:
        filters.append({"left": "volume", "operation": "greater", "right": float(inp["minVolume"])})
    if inp.get("minPrice") is not None and float(inp["minPrice"]) > 0:
        filters.append({"left": "close", "operation": "greater", "right": float(inp["minPrice"])})
    if inp.get("maxPrice") is not None and float(inp["maxPrice"]) > 0:
        filters.append({"left": "close", "operation": "less", "right": float(inp["maxPrice"])})
    if inp.get("minRsi") is not None:
        filters.append({"left": "RSI", "operation": "egreater", "right": float(inp["minRsi"])})
    if inp.get("maxRsi") is not None:
        filters.append({"left": "RSI", "operation": "eless", "right": float(inp["maxRsi"])})
    if is_stock and inp.get("maxPeRatio") is not None and float(inp["maxPeRatio"]) > 0:
        filters.append({"left": "price_earnings_ttm", "operation": "in_range", "right": [0.01, float(inp["maxPeRatio"])]})

    if sort_by == "market_cap_basic" and not is_stock:
        sort_by = "market_cap_calc"
    if sort_by == "price_earnings_ttm" and not is_stock:
        sort_by = "change"

    payload = {
        "markets": [market],
        "symbols": {"query": {"types": []}, "tickers": []},
        "options": {"lang": "en"},
        "filter": filters,
        "columns": columns,
        "sort": {"sortBy": sort_by, "sortOrder": sort_order},
        "range": [0, max_results],
    }
    return f"https://scanner.tradingview.com/{market}/scan", payload, columns


def normalize_scan_rows(raw_data: list[dict[str, Any]], columns: list[str], market: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for item in raw_data:
        sym = item.get("s") or ""
        vals = item.get("d") or []
        col_map = {col: (vals[i] if i < len(vals) else None) for i, col in enumerate(columns)}
        rec_score = _round(col_map.get("Recommend.All"), 4)
        mcap = col_map.get("market_cap_basic") if "market_cap_basic" in col_map else col_map.get("market_cap_calc")
        rows.append({
            "symbol": sym,
            "ticker": col_map.get("name"),
            "name": col_map.get("description"),
            "exchange": col_map.get("exchange"),
            "market": market,
            "close": _round(col_map.get("close"), 6),
            "changePct": _round(col_map.get("change"), 3),
            "changeAbs": _round(col_map.get("change_abs"), 6),
            "volume": _round(col_map.get("volume"), 2),
            "relativeVolume10d": _round(col_map.get("relative_volume_10d_calc"), 3),
            "marketCapUsd": _round(mcap, 2),
            "peRatioTtm": _round(col_map.get("price_earnings_ttm"), 2),
            "rsi14": _round(col_map.get("RSI"), 2),
            "macd": _round(col_map.get("MACD.macd"), 4),
            "macdSignal": _round(col_map.get("MACD.signal"), 4),
            "sma20": _round(col_map.get("SMA20"), 4),
            "sma50": _round(col_map.get("SMA50"), 4),
            "sma200": _round(col_map.get("SMA200"), 4),
            "adx14": _round(col_map.get("ADX"), 2),
            "recommendScore": rec_score,
            "technicalRating": rating_label(rec_score),
            "perfWeekPct": _round(col_map.get("Perf.W"), 2),
            "perfMonthPct": _round(col_map.get("Perf.1M"), 2),
            "perfYtdPct": _round(col_map.get("Perf.YTD"), 2),
            "sector": col_map.get("sector"),
            "chartUrl": f"https://www.tradingview.com/symbols/{sym.replace(':', '-')}/" if sym else None,
        })
    return rows
