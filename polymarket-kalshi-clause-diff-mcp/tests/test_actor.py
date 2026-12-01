"""Unit & contract-schema tests for polymarket-kalshi-clause-diff-mcp."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ACTOR_ROOT = Path(__file__).resolve().parents[1]
if str(ACTOR_ROOT) not in sys.path:
    sys.path.insert(0, str(ACTOR_ROOT))

from src.clause_diff import (
    audit_uma_and_fineprint,
    compute_match_score,
    diff_polymarket_vs_kalshi_clauses,
    infer_polymarket_fee_rate,
    pair_polymarket_and_kalshi,
)
from src.fetchers import compute_clob_vwap_profile, normalize_kalshi_market, normalize_polymarket_market


def test_actor_metadata_and_store_compliance():
    actor_json = json.loads((ACTOR_ROOT / ".actor" / "actor.json").read_text(encoding="utf-8"))
    assert len(actor_json["title"]) <= 63
    assert actor_json["minMemoryMbytes"] == 256
    assert actor_json["defaultMemoryMbytes"] == 256

    input_schema = json.loads((ACTOR_ROOT / ".actor" / "input_schema.json").read_text(encoding="utf-8"))
    for prop in input_schema["properties"].values():
        if prop.get("isSecret"):
            assert "default" not in prop

    output_schema = json.loads((ACTOR_ROOT / ".actor" / "output_schema.json").read_text(encoding="utf-8"))
    assert output_schema["actorOutputSchemaVersion"] == 1
    assert output_schema["$schema"] == "https://apify.com/schemas/v1/output.ide.json"


def test_clause_diff_detects_silent_traps():
    pm = normalize_polymarket_market(
        {
            "id": "pm-1001",
            "question": "Will the Fed cut interest rates by 25 bps in December 2026?",
            "description": (
                "This market resolves Yes if the FOMC announces a 25 bps rate cut by Dec 31, 2026 23:59 UTC. "
                "If ambiguous, a consensus of credible reporting will be used; disputed markets may resolve 50-50."
            ),
            "outcomes": '["Yes", "No"]',
            "outcomePrices": '["0.68", "0.32"]',
            "bestBid": 0.67,
            "bestAsk": 0.69,
            "liquidityNum": 85000,
            "volume24hr": 42000,
            "endDate": "2026-12-31T23:59:00Z",
            "resolutionSource": "Associated Press / credible reporting",
        }
    )
    ks = normalize_kalshi_market(
        {
            "ticker": "KXFEDDECISION-26DEC-C25",
            "title": "Will the Fed cut interest rates by 25 bps in December 2026?",
            "rules_primary": "Resolves Yes strictly according to the official Federal Reserve FOMC statement released by 11:59 PM ET on Dec 18, 2026.",
            "rules_secondary": "If postponed, settled at last traded fair value.",
            "yes_bid_dollars": 0.61,
            "yes_ask_dollars": 0.63,
            "volume_24h_fp": 18000,
            "liquidity_dollars": 40000,
            "expiration_time": "2026-12-18T23:59:00Z",
        },
        event_meta={"category": "Economics", "settlement_sources": [{"name": "Federal Reserve (federalreserve.gov)"}]},
    )

    score = compute_match_score(pm, ks)
    assert score >= 0.75

    pairs = pair_polymarket_and_kalshi([pm], [ks], min_match_score=0.5)
    assert len(pairs) == 1

    book = {"asks": [{"price": "0.69", "size": "500"}, {"price": "0.70", "size": "1500"}, {"price": "0.75", "size": "20000"}]}
    fee_rate = infer_polymarket_fee_rate(pm)
    assert fee_rate == 0.01
    clob_prof = compute_clob_vwap_profile(book, pm["yesAsk"], fee_rate)
    assert clob_prof["notionalTiers"]["$100"]["fillable"] is True
    assert clob_prof["notionalTiers"]["$1000"]["vwap"] >= 0.69

    diff = diff_polymarket_vs_kalshi_clauses(pm, ks, score, clob_profile=clob_prof)
    codes = {f["code"] for f in diff["clauseDiffFlags"]}
    assert "SETTLEMENT_CUTOFF_DATE_DIFF" in codes
    assert "SETTLEMENT_TIMEZONE_DIFF" in codes
    assert "MEDIA_CONSENSUS_VS_OFFICIAL_FILING" in codes
    assert diff["umaDisputeRiskScore"] >= 55
    assert diff["probabilityGap"] == 0.06


def test_uma_fineprint_trap_detection():
    pm_complex = {
        "marketId": "pm-bankruptcy",
        "title": "Anthropic announces bankruptcy by Dec 31, 2027?",
        "description": (
            "Resolves Yes if Anthropic files Chapter 11 or an involuntary petition results in an order for relief. "
            "Excludes SPV entities and out-of-court debt restructurings. " + ("x" * 2600)
        ),
        "resolutionSource": "",
    }
    score, tier, traps = audit_uma_and_fineprint(pm_complex)
    trap_codes = {t["code"] for t in traps}
    assert "BANKRUPTCY_CARVEOUT" in trap_codes
    assert "LONG_LEGAL_FINEPRINT" in trap_codes
    assert score >= 45
    assert tier in ("MEDIUM", "HIGH", "CRITICAL")
