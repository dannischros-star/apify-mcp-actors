"""Pure TradingView scanner query builder and response normalizer.

v1.1: intraday/weekly/monthly timeframes for every technical column, 15 presets (52-week highs/lows, trend,
MACD, premarket, earnings week, dividends, ...), local-currency correct market caps, bare-ticker lookups and an
LLM-friendly `trendSignals` summary per symbol.
"""
from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any

VALID_MARKETS = {
    "america", "crypto", "forex", "china", "hongkong", "japan", "uk", "germany", "india",
    "canada", "australia", "korea", "taiwan", "brazil", "france", "singapore",
}
TIMEFRAMES = {"1D": "", "1W": "|1W", "1M": "|1M", "4h": "|240", "1h": "|60", "15m": "|15", "5m": "|5", "1m": "|1"}
# Columns that depend on the chart timeframe (suffixed with |60, |240, ... for intraday screening).
TECH_COLUMNS = {
    "change", "RSI", "MACD.macd", "MACD.signal", "SMA20", "SMA50", "SMA200", "EMA20", "ADX", "ATR",
    "Recommend.All",
}

_COMMON = [
    "name", "description", "exchange", "currency", "close", "change", "change_abs", "volume",
    "relative_volume_10d_calc", "RSI", "MACD.macd", "MACD.signal", "SMA20", "SMA50", "SMA200", "EMA20", "ADX",
    "ATR", "Recommend.All", "Volatility.D", "price_52_week_high", "price_52_week_low", "high", "low",
    "Perf.W", "Perf.1M", "Perf.3M", "Perf.6M", "Perf.YTD", "Perf.Y",
]
STOCK_COLUMNS = _COMMON + [
    "market_cap_basic", "price_earnings_ttm", "dividend_yield_recent", "earnings_release_next_date",
    "beta_1_year", "average_volume_10d_calc", "gap", "sector", "industry",
]
US_ONLY_COLUMNS = ["premarket_change"]
CRYPTO_FOREX_COLUMNS = _COMMON + ["market_cap_calc"]

# Approximate local-currency units per 1 USD, used only to translate USD thresholds (e.g. "$10B large cap") into
# each market's market-cap currency. Precision is not needed for a screening floor.
FX_PER_USD = {
    "america": 1.0, "crypto": 1.0, "forex": 1.0, "japan": 150.0, "china": 7.2, "hongkong": 7.8, "india": 85.0,
    "uk": 0.79, "germany": 0.92, "france": 0.92, "canada": 1.37, "australia": 1.53, "korea": 1400.0,
    "taiwan": 32.0, "brazil": 5.5, "singapore": 1.34,
}

PRESETS = (
    "top_gainers", "top_losers", "unusual_volume", "oversold_rsi", "overbought_rsi", "value_large_cap",
    "strong_buy_momentum", "new_52w_high", "new_52w_low", "golden_cross_trend", "macd_bullish",
    "premarket_gainers", "earnings_this_week", "high_dividend", "custom",
)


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


def _tf(col: str, suffix: str) -> str:
    return f"{col}{suffix}" if col in TECH_COLUMNS and suffix else col


def _num(inp: dict[str, Any], key: str) -> float | None:
    val = inp.get(key)
    if val is None or val == "":
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def build_scan_payload(inp: dict[str, Any]) -> tuple[str, dict[str, Any], list[str]]:
    """Build (endpoint_url, request_json, columns) from Actor input."""
    market = str(inp.get("market") or "america").strip().lower()
    if market not in VALID_MARKETS:
        market = "america"
    tf_key = str(inp.get("timeframe") or "1D").strip()
    suffix = TIMEFRAMES.get(tf_key, "")
    is_stock = market not in ("crypto", "forex")
    base_cols = list(STOCK_COLUMNS if is_stock else CRYPTO_FOREX_COLUMNS)
    if market == "america":
        base_cols += US_ONLY_COLUMNS
    columns = [_tf(c, suffix) for c in base_cols]
    max_results = max(1, min(500, int(_num(inp, "maxResults") or 15)))
    url = f"https://scanner.tradingview.com/{market}/scan"

    raw_symbols = [str(s).strip().upper() for s in (inp.get("symbols") or []) if str(s).strip()]
    if raw_symbols:
        qualified = [s for s in raw_symbols if ":" in s]
        bare = [s for s in raw_symbols if ":" not in s]
        if qualified and not bare:
            payload = {"symbols": {"tickers": qualified[:max_results], "query": {"types": []}},
                       "columns": columns, "options": {"lang": "en"}}
        else:
            names = bare + [s.split(":", 1)[1] for s in qualified]
            payload = {
                "filter": [{"left": "name", "operation": "in_range", "right": names[:max_results]}],
                "columns": columns,
                "options": {"lang": "en"},
                "sort": {"sortBy": "market_cap_basic" if is_stock else "volume", "sortOrder": "desc"},
                "range": [0, max(len(names) * 3, max_results)],
            }
        return url, payload, columns

    preset = str(inp.get("preset") or "top_gainers").strip().lower()
    if preset not in PRESETS:
        preset = "top_gainers"
    filters: list[dict[str, Any]] = []
    sort_by = str(inp.get("sortBy") or "").strip()
    sort_order = str(inp.get("sortOrder") or "desc").strip().lower()
    if sort_order not in ("asc", "desc"):
        sort_order = "desc"
    explicit_sort = bool(sort_by)

    def default_sort(col: str, order: str) -> None:
        nonlocal sort_by, sort_order
        if not explicit_sort:
            sort_by, sort_order = col, order

    # Liquidity guard for presets so OTC / zero-volume junk does not dominate.
    if is_stock and preset != "custom":
        filters.append({"left": "type", "operation": "in_range", "right": ["stock", "dr"]})
        if _num(inp, "minVolume") is None:
            filters.append({"left": "volume", "operation": "greater", "right": 500_000 if market == "america" else 100_000})
        if _num(inp, "minPrice") is None and market == "america":
            filters.append({"left": "close", "operation": "greater", "right": 2})
    elif market == "crypto" and preset != "custom" and not inp.get("exchange"):
        filters.append({"left": "exchange", "operation": "in_range", "right": ["BINANCE", "COINBASE", "BYBIT", "OKX"]})
        if _num(inp, "minVolume") is None:
            filters.append({"left": "volume", "operation": "greater", "right": 100_000})

    t = lambda c: _tf(c, suffix)  # noqa: E731
    fx = FX_PER_USD.get(market, 1.0)
    if preset == "top_gainers":
        filters.append({"left": t("change"), "operation": "greater", "right": 0})
        default_sort(t("change"), "desc")
    elif preset == "top_losers":
        filters.append({"left": t("change"), "operation": "less", "right": 0})
        default_sort(t("change"), "asc")
    elif preset == "unusual_volume":
        filters.append({"left": "relative_volume_10d_calc", "operation": "greater", "right": 2.0})
        default_sort("relative_volume_10d_calc", "desc")
    elif preset == "oversold_rsi":
        filters.append({"left": t("RSI"), "operation": "in_range", "right": [1, 30]})
        default_sort(t("RSI"), "asc")
    elif preset == "overbought_rsi":
        filters.append({"left": t("RSI"), "operation": "in_range", "right": [70, 99]})
        default_sort(t("RSI"), "desc")
    elif preset == "value_large_cap" and is_stock:
        filters.append({"left": "market_cap_basic", "operation": "greater", "right": 10_000_000_000 * fx})
        filters.append({"left": "price_earnings_ttm", "operation": "in_range", "right": [0.1, 20]})
        default_sort("market_cap_basic", "desc")
    elif preset == "strong_buy_momentum":
        filters.append({"left": t("Recommend.All"), "operation": "greater", "right": 0.5})
        default_sort(t("Recommend.All"), "desc")
    elif preset == "new_52w_high":
        filters.append({"left": "high", "operation": "egreater", "right": "price_52_week_high"})
        default_sort(t("change"), "desc")
    elif preset == "new_52w_low":
        filters.append({"left": "low", "operation": "eless", "right": "price_52_week_low"})
        default_sort(t("change"), "asc")
    elif preset == "golden_cross_trend":
        filters.append({"left": t("SMA50"), "operation": "greater", "right": t("SMA200")})
        filters.append({"left": "close", "operation": "greater", "right": t("SMA50")})
        default_sort("Perf.1M", "desc")
    elif preset == "macd_bullish":
        filters.append({"left": t("MACD.macd"), "operation": "greater", "right": t("MACD.signal")})
        filters.append({"left": t("MACD.macd"), "operation": "less", "right": 0})
        default_sort(t("change"), "desc")
    elif preset == "premarket_gainers" and market == "america":
        filters.append({"left": "premarket_change", "operation": "greater", "right": 0})
        default_sort("premarket_change", "desc")
    elif preset == "earnings_this_week" and is_stock:
        now = int(time.time())
        filters.append({"left": "earnings_release_next_date", "operation": "in_range", "right": [now, now + 7 * 86400]})
        default_sort("market_cap_basic", "desc")
    elif preset == "high_dividend" and is_stock:
        filters.append({"left": "dividend_yield_recent", "operation": "greater", "right": 4})
        filters.append({"left": "market_cap_basic", "operation": "greater", "right": 2_000_000_000 * fx})
        default_sort("dividend_yield_recent", "desc")

    mcap_col = "market_cap_basic" if is_stock else "market_cap_calc"
    if inp.get("exchange"):
        filters.append({"left": "exchange", "operation": "equal", "right": str(inp["exchange"]).strip().upper()})
    if is_stock and inp.get("sector"):
        filters.append({"left": "sector", "operation": "equal", "right": str(inp["sector"]).strip()})
    for key, col, op, scale in (("minMarketCapUsd", mcap_col, "greater", fx), ("minVolume", "volume", "greater", 1.0),
                                ("minPrice", "close", "greater", 1.0), ("maxPrice", "close", "less", 1.0)):
        val = _num(inp, key)
        if val is not None and val > 0:
            filters.append({"left": col, "operation": op, "right": val * scale})
    if _num(inp, "minRsi") is not None:
        filters.append({"left": t("RSI"), "operation": "egreater", "right": _num(inp, "minRsi")})
    if _num(inp, "maxRsi") is not None:
        filters.append({"left": t("RSI"), "operation": "eless", "right": _num(inp, "maxRsi")})
    if is_stock and (_num(inp, "maxPeRatio") or 0) > 0:
        filters.append({"left": "price_earnings_ttm", "operation": "in_range", "right": [0.01, _num(inp, "maxPeRatio")]})

    if not sort_by:
        sort_by, sort_order = t("change"), "desc"
    if sort_by in TECH_COLUMNS:
        sort_by = t(sort_by)
    if sort_by == "market_cap_basic" and not is_stock:
        sort_by = "market_cap_calc"
    if sort_by in ("price_earnings_ttm", "dividend_yield_recent") and not is_stock:
        sort_by = t("change")

    payload = {
        "markets": [market],
        "symbols": {"query": {"types": []}, "tickers": []},
        "options": {"lang": "en"},
        "filter": filters,
        "columns": columns,
        "sort": {"sortBy": sort_by, "sortOrder": sort_order},
        "range": [0, max_results],
    }
    return url, payload, columns


def _trend_signals(r: dict[str, Any]) -> list[str]:
    sig: list[str] = []
    close, s50, s200 = r.get("close"), r.get("sma50"), r.get("sma200")
    if isinstance(close, float) and isinstance(s200, float):
        sig.append("above_sma200" if close > s200 else "below_sma200")
    if isinstance(s50, float) and isinstance(s200, float):
        sig.append("sma50_above_sma200" if s50 > s200 else "sma50_below_sma200")
    if isinstance(r.get("macd"), float) and isinstance(r.get("macdSignal"), float):
        sig.append("macd_above_signal" if r["macd"] > r["macdSignal"] else "macd_below_signal")
    rsi = r.get("rsi14")
    if isinstance(rsi, float):
        if rsi >= 70:
            sig.append("rsi_overbought")
        elif rsi <= 30:
            sig.append("rsi_oversold")
    dist = r.get("distanceFrom52wHighPct")
    if isinstance(dist, float) and dist >= -2.0:
        sig.append("near_52w_high")
    if isinstance(r.get("relativeVolume10d"), float) and r["relativeVolume10d"] >= 2:
        sig.append("unusual_volume")
    return sig


def normalize_scan_rows(raw_data: list[dict[str, Any]], columns: list[str], market: str,
                        timeframe: str = "1D", wanted: list[str] | None = None) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    wanted_set = {w.upper() for w in (wanted or [])}
    for item in raw_data:
        sym = item.get("s") or ""
        vals = item.get("d") or []
        col_map = {col.split("|", 1)[0]: (vals[i] if i < len(vals) else None) for i, col in enumerate(columns)}
        if wanted_set and str(col_map.get("name") or "").upper() not in wanted_set and sym.upper() not in wanted_set:
            continue
        rec_score = _round(col_map.get("Recommend.All"), 4)
        mcap = col_map.get("market_cap_basic") if "market_cap_basic" in col_map else col_map.get("market_cap_calc")
        currency = col_map.get("currency")
        close = _round(col_map.get("close"), 6)
        high52 = _round(col_map.get("price_52_week_high"), 6)
        earn = col_map.get("earnings_release_next_date")
        row = {
            "symbol": sym,
            "ticker": col_map.get("name"),
            "name": col_map.get("description"),
            "exchange": col_map.get("exchange"),
            "market": market,
            "timeframe": timeframe,
            "currency": currency,
            "close": close,
            "changePct": _round(col_map.get("change"), 3),
            "changeAbs": _round(col_map.get("change_abs"), 6),
            "volume": _round(col_map.get("volume"), 2),
            "relativeVolume10d": _round(col_map.get("relative_volume_10d_calc"), 3),
            "avgVolume10d": _round(col_map.get("average_volume_10d_calc"), 2),
            "marketCap": _round(mcap, 2),
            "marketCapUsd": _round(mcap, 2) if currency == "USD" else None,
            "peRatioTtm": _round(col_map.get("price_earnings_ttm"), 2),
            "dividendYieldPct": _round(col_map.get("dividend_yield_recent"), 3),
            "nextEarningsDate": (datetime.fromtimestamp(earn, tz=timezone.utc).date().isoformat()
                                 if isinstance(earn, (int, float)) and earn > 0 else None),
            "beta1y": _round(col_map.get("beta_1_year"), 3),
            "rsi14": _round(col_map.get("RSI"), 2),
            "macd": _round(col_map.get("MACD.macd"), 4),
            "macdSignal": _round(col_map.get("MACD.signal"), 4),
            "sma20": _round(col_map.get("SMA20"), 4),
            "sma50": _round(col_map.get("SMA50"), 4),
            "sma200": _round(col_map.get("SMA200"), 4),
            "ema20": _round(col_map.get("EMA20"), 4),
            "adx14": _round(col_map.get("ADX"), 2),
            "atr14": _round(col_map.get("ATR"), 4),
            "volatilityDayPct": _round(col_map.get("Volatility.D"), 3),
            "high52w": high52,
            "low52w": _round(col_map.get("price_52_week_low"), 6),
            "distanceFrom52wHighPct": round((close / high52 - 1.0) * 100.0, 2) if close and high52 else None,
            "gapPct": _round(col_map.get("gap"), 3),
            "premarketChangePct": _round(col_map.get("premarket_change"), 3),
            "recommendScore": rec_score,
            "technicalRating": rating_label(rec_score),
            "perfWeekPct": _round(col_map.get("Perf.W"), 2),
            "perfMonthPct": _round(col_map.get("Perf.1M"), 2),
            "perf3MonthPct": _round(col_map.get("Perf.3M"), 2),
            "perf6MonthPct": _round(col_map.get("Perf.6M"), 2),
            "perfYtdPct": _round(col_map.get("Perf.YTD"), 2),
            "perfYearPct": _round(col_map.get("Perf.Y"), 2),
            "sector": col_map.get("sector"),
            "industry": col_map.get("industry"),
            "chartUrl": f"https://www.tradingview.com/symbols/{sym.replace(':', '-')}/" if sym else None,
        }
        row["trendSignals"] = _trend_signals(row)
        rows.append(row)
    return rows
