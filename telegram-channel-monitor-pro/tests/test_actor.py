"""Unit + live integration tests for telegram-channel-monitor-pro."""
import re
import httpx
from src.parser import (
    format_output,
    matches_filters,
    normalize_channel,
    parse_channel_page,
    parse_compact_number,
    parse_iso_utc,
)


def test_normalize_channel():
    assert normalize_channel("durov") == "durov"
    assert normalize_channel("@Telegram") == "Telegram"
    assert normalize_channel("https://t.me/s/durov") == "durov"
    assert normalize_channel("https://t.me/durov/577") == "durov"
    assert normalize_channel("   ") is None
    assert normalize_channel("bad handle!") is None


def test_parse_compact_number():
    assert parse_compact_number("647K") == 647_000
    assert parse_compact_number("9.85M") == 9_850_000
    assert parse_compact_number("1,234") == 1234
    assert parse_compact_number("42") == 42
    assert parse_compact_number(None) is None


def test_filters_and_compact_mode():
    msg = {
        "channel": "crypto_alpha",
        "channelTitle": "Crypto Alpha",
        "channelSubscribers": 50000,
        "messageId": 105,
        "url": "https://t.me/crypto_alpha/105",
        "publishedAt": "2026-11-28T12:00:00+00:00",
        "text": "Breaking: $SOL breakout above resistance #solana @sol_whale",
        "views": 12500,
        "totalReactions": 310,
        "reactions": [{"emoji": "fire", "count": 310}],
        "mediaTypes": ["photo"],
        "forwardedFrom": None,
        "replyToUrl": None,
        "hashtags": ["#solana"],
        "mentions": ["@sol_whale"],
        "links": ["https://example.com"],
    }
    assert matches_filters(msg, since_message_id=100, include_keywords=["sol"], min_views=1000) == (True, False)
    assert matches_filters(msg, since_message_id=105) == (False, True)
    assert matches_filters(msg, since_dt=parse_iso_utc("2026-11-29")) == (False, True)
    assert matches_filters(msg, exclude_keywords=["breakout"]) == (False, False)
    assert matches_filters(msg, regex_compiled=re.compile(r"\$(BTC|SOL)\b")) == (True, False)
    compact = format_output(msg, compact_llm_mode=True)
    assert "reactions" not in compact and "links" not in compact
    assert compact["messageId"] == 105


def test_live_durov_channel_parse():
    r = httpx.get("https://t.me/s/durov", headers={"User-Agent": "Mozilla/5.0"}, timeout=15, follow_redirects=True)
    assert r.status_code == 200
    info, msgs, prev_before = parse_channel_page(r.text, "durov")
    assert info["channel"] == "durov"
    assert info["channelSubscribers"] and info["channelSubscribers"] > 1_000_000
    assert len(msgs) >= 10
    assert msgs[0]["messageId"] > msgs[-1]["messageId"]
    assert prev_before is not None and prev_before < msgs[0]["messageId"]
