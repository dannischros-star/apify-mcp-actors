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
