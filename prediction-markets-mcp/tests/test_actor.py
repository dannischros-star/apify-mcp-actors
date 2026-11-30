"""Unit tests for Prediction Markets MCP."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.markets import (
    filter_and_sort_markets,
    parse_kalshi_market,
    parse_manifold_market,
    parse_polymarket_market,
)


def test_parse_polymarket_kalshi_manifold_and_sort():
    pm = parse_polymarket_market(
        {
            "id": "101",
            "question": "Will the Fed cut rates in December 2026?",
            "slug": "fed-cut-dec-2026",
            "outcomes": '["Yes", "No"]',
            "outcomePrices": '["0.68", "0.32"]',
            "bestBid": 0.67,
            "bestAsk": 0.69,
            "volumeNum": 5000000,
            "volume24hr": 750000,
            "liquidityNum": 420000,
            "endDate": "2026-12-18T19:00:00Z",
            "active": True,
            "closed": False,
        }
    )
    assert pm["yesProbability"] == 0.68
    assert pm["noProbability"] == 0.32
    assert pm["spread"] == 0.02
    assert pm["url"] == "https://polymarket.com/event/fed-cut-dec-2026"

    ka = parse_kalshi_market(
        {
            "ticker": "KXFEDDECISION-26DEC-CUT25",
            "event_ticker": "KXFEDDECISION-26DEC",
            "title": "Fed rate decision December 2026",
            "yes_sub_title": "Cut 25 bps",
            "yes_bid_dollars": "0.6400",
            "yes_ask_dollars": "0.6800",
            "last_price_dollars": "0.6600",
            "previous_price_dollars": "0.6100",
            "volume_fp": "120000",
            "volume_24h_fp": "45000",
            "open_interest_fp": "80000",
            "close_time": "2026-12-16T19:00:00Z",
            "status": "active",
        },
        event_meta={"category": "Economics", "series_ticker": "KXFEDDECISION"},
    )
    assert ka["yesProbability"] == 0.66
    assert ka["spread"] == 0.04
    assert ka["oneDayChange"] == 0.05
    assert ka["category"] == "Economics"

    mf = parse_manifold_market(
        {
            "id": "mf1",
            "question": "Will the Fed cut rates in Dec 2026?",
            "slug": "fed-cut-dec-2026-mf",
            "url": "https://manifold.markets/u/fed-cut-dec-2026-mf",
            "probability": 0.71,
            "volume": 25000,
            "volume24Hours": 1200,
            "totalLiquidity": 8500,
            "closeTime": 1797619200000,
            "isResolved": False,
        }
    )
    assert mf["yesProbability"] == 0.71
    assert mf["closeTimeIso"].startswith("2026-12-")

    merged = filter_and_sort_markets([mf, ka, pm], query="Fed", sort_by="volume_24h", max_results=10)
    assert [m["platform"] for m in merged] == ["polymarket", "kalshi", "manifold"]
