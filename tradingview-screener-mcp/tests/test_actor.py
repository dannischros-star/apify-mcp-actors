"""Unit + live integration tests for tradingview-screener-mcp."""
import httpx
from src.screener import build_scan_payload, normalize_scan_rows, rating_label


def test_rating_label():
    assert rating_label(0.65) == "STRONG_BUY"
    assert rating_label(0.20) == "BUY"
    assert rating_label(0.0) == "NEUTRAL"
    assert rating_label(-0.25) == "SELL"
    assert rating_label(-0.75) == "STRONG_SELL"
    assert rating_label(None) == "UNKNOWN"


def test_live_us_top_gainers_and_symbol_lookup():
    url, payload, cols = build_scan_payload({"market": "america", "preset": "top_gainers", "maxResults": 5})
    r = httpx.post(url, json=payload, headers={"User-Agent": "Mozilla/5.0"}, timeout=15)
    assert r.status_code == 200
    rows = normalize_scan_rows(r.json().get("data") or [], cols, "america")
    assert len(rows) == 5
    assert rows[0]["changePct"] is not None and rows[0]["changePct"] > 0
    assert rows[0]["technicalRating"] in ("STRONG_BUY", "BUY", "NEUTRAL", "SELL", "STRONG_SELL", "UNKNOWN")

    url2, payload2, cols2 = build_scan_payload({"market": "america", "symbols": ["NASDAQ:AAPL", "NASDAQ:NVDA"]})
    r2 = httpx.post(url2, json=payload2, headers={"User-Agent": "Mozilla/5.0"}, timeout=15)
    assert r2.status_code == 200
    rows2 = normalize_scan_rows(r2.json().get("data") or [], cols2, "america")
    assert {x["symbol"] for x in rows2} == {"NASDAQ:AAPL", "NASDAQ:NVDA"}
    assert all(x["close"] and x["close"] > 0 for x in rows2)


# ---------------------------------------------------------------- v1.1: timeframes, presets, currency, tickers
def _filters(payload):
    return {(f["left"], f["operation"], str(f["right"])) for f in payload.get("filter", [])}


def test_timeframe_suffix_applies_to_columns_filters_and_sort():
    url, payload, cols = build_scan_payload({"market": "crypto", "preset": "oversold_rsi", "timeframe": "1h"})
    assert url.endswith("/crypto/scan")
    assert "RSI|60" in cols and "MACD.macd|60" in cols and "close" in cols and "Volatility.D" in cols
    assert ("RSI|60", "in_range", "[1, 30]") in _filters(payload)
    assert payload["sort"] == {"sortBy": "RSI|60", "sortOrder": "asc"}


def test_new_presets_build_field_comparisons():
    _, p, _ = build_scan_payload({"market": "america", "preset": "new_52w_high"})
    assert ("high", "egreater", "price_52_week_high") in _filters(p)
    _, p, _ = build_scan_payload({"market": "america", "preset": "golden_cross_trend", "timeframe": "4h"})
    assert ("SMA50|240", "greater", "SMA200|240") in _filters(p) and ("close", "greater", "SMA50|240") in _filters(p)
    _, p, cols = build_scan_payload({"market": "america", "preset": "premarket_gainers"})
    assert "premarket_change" in cols and p["sort"]["sortBy"] == "premarket_change"
    _, p, _ = build_scan_payload({"market": "japan", "preset": "value_large_cap"})
    assert ("market_cap_basic", "greater", str(10_000_000_000 * 150.0)) in _filters(p)


def test_bare_tickers_use_name_filter():
    _, p, _ = build_scan_payload({"market": "america", "symbols": ["aapl", "BRK.B"]})
    assert p["filter"] == [{"left": "name", "operation": "in_range", "right": ["AAPL", "BRK.B"]}]
    _, p2, _ = build_scan_payload({"market": "america", "symbols": ["NASDAQ:AAPL"]})
    assert p2["symbols"]["tickers"] == ["NASDAQ:AAPL"]


def test_normalize_currency_and_signals():
    cols = ["name", "currency", "close", "market_cap_basic", "price_52_week_high", "SMA50|60", "SMA200|60", "RSI|60",
            "earnings_release_next_date"]
    rows = normalize_scan_rows(
        [{"s": "TSE:7203", "d": ["7203", "JPY", 3409.0, 4.0e13, 3500.0, 3300.0, 3100.0, 75.0, 1801742400]}],
        cols, "japan", timeframe="1h")
    r = rows[0]
    assert r["marketCap"] == 4.0e13 and r["marketCapUsd"] is None and r["currency"] == "JPY"
    assert r["timeframe"] == "1h" and r["rsi14"] == 75.0 and r["nextEarningsDate"] == "2027-02-04"
    assert "near_52w_high" not in r["trendSignals"] and "rsi_overbought" in r["trendSignals"]
    assert "sma50_above_sma200" in r["trendSignals"]
