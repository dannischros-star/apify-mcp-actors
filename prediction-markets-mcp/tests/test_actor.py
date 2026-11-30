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


# ---------------------------------------------------------------- v1.1: Kalshi search, matching, arbitrage
from src.main import build_pair_rows
from src.markets import parse_kalshi_search_market
from src.matching import arbitrage, extract_features, kalshi_taker_fee, match_markets, pair_score


def _q(platform, mid, title, p, bid=None, ask=None, close="2026-12-09T19:00:00Z", real=True):
    return {"platform": platform, "marketId": mid, "title": title, "yesProbability": p, "yesBid": bid,
            "yesAsk": ask, "closeTimeIso": close, "isRealMoney": real, "url": f"https://x/{mid}"}


def test_feature_extraction_numbers_and_styles():
    f = extract_features("Will the Federal Reserve Hike rates by >25bps at their December 2026 meeting?")
    assert f["numbers"] == {"25+bps"} and f["direction"] == {"hike"} and f["years"] == {"2026"}
    assert extract_features("Will Bitcoin reach $95,000 by December 31, 2026?")["style"] == "barrier"
    assert extract_features("Bitcoin price on Dec 31, 2026? ($95,000 or above)")["numbers"] == {"95000"}
    assert extract_features("Tesla market cap above $1.5T by 2027?")["numbers"] == {"1.5e+12"}


def test_pair_score_accepts_paraphrase_and_rejects_traps():
    idf: dict = {}
    poly = extract_features("Will the Fed decrease interest rates by 25 bps after the December 2026 meeting?")
    kal = extract_features("Will the Federal Reserve Cut rates by 25bps at their December 2026 meeting?")
    assert pair_score(poly, kal, idf)[0] >= 0.9
    hike = extract_features("Will the Federal Reserve Hike rates by 25bps at their December 2026 meeting?")
    assert pair_score(poly, hike, idf)[0] == 0.0
    big = extract_features("Will the Fed decrease interest rates by 50+ bps after the December 2026 meeting?")
    assert pair_score(poly, big, idf)[0] == 0.0
    pres = extract_features("Will Jon Ossoff be the Democratic Presidential nominee in 2028?")
    vp = extract_features("Will Jon Ossoff be the 2028 Democratic Vice-Presidential nominee?")
    assert pair_score(pres, vp, idf) == (0.0, ["different office (president vs vice-president)"])
    neg = extract_features("Will the Fed not cut rates in December 2026?")
    assert pair_score(poly, neg, idf)[0] == 0.0
    touch = extract_features("Will Bitcoin reach $95,000 by December 31, 2026?")
    close = extract_features("Bitcoin price on Dec 31, 2026? ($95,000 or above)")
    _s, notes = pair_score(touch, close, idf)
    assert any("resolution differs" in n for n in notes)


def test_match_markets_is_one_to_one_across_platforms():
    rows = [
        _q("polymarket", "p1", "Will the Fed increase interest rates by 25 bps after the December 2026 meeting?", 0.9645, 0.964, 0.965),
        _q("kalshi", "k1", "Will the Federal Reserve Hike rates by 25bps at their December 2026 meeting?", 0.945, 0.94, 0.95),
        _q("kalshi", "k2", "Will the Federal Reserve Hike rates by >25bps at their December 2026 meeting?", 0.025, 0.02, 0.03),
        _q("polymarket", "p2", "Will the Fed increase interest rates by 25 bps after the January 2027 meeting?", 0.53, 0.52, 0.54,
           close="2027-01-27T19:00:00Z"),
    ]
    pairs = match_markets(rows)
    assert [(rows[p["a"]]["marketId"], rows[p["b"]]["marketId"]) for p in pairs] == [("p1", "k1")]


def test_arbitrage_math_and_fees():
    assert kalshi_taker_fee(0.5) == 0.02 and kalshi_taker_fee(0.95) == 0.01 and kalshi_taker_fee(1.0) is None
    a = _q("polymarket", "p1", "x", 0.9645, 0.964, 0.965)
    b = _q("kalshi", "k1", "x", 0.945, 0.94, 0.95)
    arb = arbitrage(a, b)
    assert arb["grossEdge"] == 0.014 and arb["netEdgeEstimate"] == 0.004
    assert arb["strategy"].startswith("Buy YES on kalshi at 0.950 + buy NO on polymarket at 0.036")


def test_pair_rows_flag_arbitrage_only_when_safe():
    rows = [
        _q("polymarket", "p1", "Will the Fed increase interest rates by 25 bps after the December 2026 meeting?", 0.9645, 0.964, 0.965),
        _q("kalshi", "k1", "Will the Federal Reserve Hike rates by 25bps at their December 2026 meeting?", 0.945, 0.94, 0.95),
        _q("manifold", "m1", "Will the Fed increase interest rates by 25 bps after the December 2026 meeting?", 0.80, real=False),
    ]
    out = build_pair_rows(rows, match_markets(rows), min_gap=0.0)
    arbs = [r for r in out if r["isArbitrage"]]
    assert len(arbs) == 1 and {arbs[0]["legA"]["platform"], arbs[0]["legB"]["platform"]} == {"polymarket", "kalshi"}
    play = [r for r in out if "manifold" in (r["legA"]["platform"], r["legB"]["platform"])]
    assert play and all(not r["isArbitrage"] and r["strategy"] is None for r in play)
    assert all(r["caveats"][-1].startswith("Automated title matching") for r in out)


def test_parse_kalshi_search_market():
    ev = {"event_ticker": "KXFEDDECISION-26DEC", "series_ticker": "KXFEDDECISION", "category": "Economics",
          "event_title": "Fed decision in December?"}
    m = {"ticker": "KXFEDDECISION-26DEC-H25", "yes_subtitle": "Hike 25bps", "yes_bid_dollars": "0.9400",
         "yes_ask_dollars": "0.9500", "last_price_dollars": "0.9500", "previous_price_dollars": "0.9400",
         "close_ts": "2026-12-09T18:59:00Z", "volume": 11792040, "result": "",
         "title": "Will the Federal Reserve Hike rates by 25bps at their December 2026 meeting?"}
    r = parse_kalshi_search_market(m, ev)
    assert r["yesProbability"] == 0.945 and r["spread"] == 0.01 and r["category"] == "Economics"
    assert r["title"].endswith("December 2026 meeting? (Hike 25bps)") is False or "Hike" in r["title"]
    assert r["closeTimeIso"] == "2026-12-09T18:59:00Z" and r["currency"] == "USD" and r["isRealMoney"] is True
    strike = parse_kalshi_search_market(dict(m, title="Bitcoin price on Nov 30, 2026?", yes_subtitle="$59,000 or above"), ev)
    assert strike["title"] == "Bitcoin price on Nov 30, 2026? ($59,000 or above)"
