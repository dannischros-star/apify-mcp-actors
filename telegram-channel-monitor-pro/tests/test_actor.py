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


# ---------------------------------------------------------------- v1.1: word matching, cursors, budget stop
import asyncio
from types import SimpleNamespace

import src.main as tg_main
from src.main import RunConfig, cursor_key, sanitize_store_name, scan_channel
from src.parser import compile_keywords, find_keywords


def test_whole_word_keywords_avoid_false_positives():
    kws = compile_keywords(["AI", "SOL", "ETH", "$BTC", "比特币"])
    assert find_keywords("She said the solution uses a method", kws) == []
    assert find_keywords("New AI model; $SOL and ETH pump; $BTC flat", kws) == ["AI", "SOL", "ETH", "$BTC"]
    assert find_keywords("今天比特币大涨", kws) == ["比特币"]
    assert find_keywords("said", compile_keywords(["ai"], "substring")) == ["ai"]
    msg = {"messageId": 5, "text": "AI agents are here", "views": 10}
    assert matches_filters(msg, include_keywords=compile_keywords(["ai"])) == (True, False)
    assert msg["matchedKeywords"] == ["ai"]


def test_store_name_and_cursor_key():
    assert sanitize_store_name("Telegram Monitor State!!") == "telegram-monitor-state"
    assert sanitize_store_name("") == "telegram-monitor-state"
    assert sanitize_store_name("my_crypto--alerts") == "my-crypto-alerts"
    assert cursor_key("Durov") == "cursor-durov"


def _page(ids: list[int], before: int | None) -> str:
    msgs = "".join(
        f'<div class="tgme_widget_message_wrap"><div class="tgme_widget_message" data-post="demo/{i}">'
        f'<div class="tgme_widget_message_text">post {i} about AI</div>'
        f'<time class="time" datetime="2026-11-{10 + i % 20:02d}T10:00:00+00:00"></time>'
        f'<span class="tgme_widget_message_views">1.{i}K</span></div></div>'
        for i in sorted(ids)
    )
    more = f'<a class="tme_messages_more" data-before="{before}"></a>' if before else ""
    return (
        '<div class="tgme_channel_info_header_title">Demo</div>'
        '<div class="tgme_channel_info_counter"><span class="counter_value">12K</span>'
        '<span class="counter_type">subscribers</span></div>' + more + msgs
    )


def _demo_client() -> httpx.AsyncClient:
    pages = {None: _page(list(range(101, 111)), 101), "101": _page(list(range(91, 101)), 91), "91": _page(list(range(81, 91)), None)}

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=pages[request.url.params.get("before")])

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def _cfg(**kw) -> RunConfig:
    base = dict(max_per_channel=100, max_pages=10, delay_sec=0.0, since_message_id=None, since_dt=None,
                include_kw=[], exclude_kw=[], regex=None, min_views=0, compact=True)
    base.update(kw)
    return RunConfig(**base)


def _patch_push(monkeypatch, limit_after: int | None = None):
    pushed: list[dict] = []

    async def fake_push(batch, charged_event_name=None):
        assert charged_event_name == "channel-message"
        room = len(batch) if limit_after is None else max(0, limit_after - len(pushed))
        pushed.extend(batch[:room])
        return SimpleNamespace(event_charge_limit_reached=limit_after is not None and len(pushed) >= limit_after,
                               charged_count=min(room, len(batch)))

    monkeypatch.setattr(tg_main.Actor, "push_data", fake_push)
    return pushed


def test_scan_stops_at_cursor_and_advances_it(monkeypatch):
    pushed = _patch_push(monkeypatch)

    async def run():
        async with _demo_client() as c:
            return await scan_channel(c, "demo", _cfg(), cursor=95)

    res = asyncio.run(run())
    assert [m["messageId"] for m in pushed] == list(range(110, 95, -1))
    assert res["stopReason"] == "cursor_reached" and res["newCursor"] == 110 and res["previousCursor"] == 95


def test_scan_first_run_paginates_and_respects_max(monkeypatch):
    pushed = _patch_push(monkeypatch)

    async def run():
        async with _demo_client() as c:
            return await scan_channel(c, "demo", _cfg(max_per_channel=25), cursor=None)

    res = asyncio.run(run())
    assert len(pushed) == 25 and pushed[0]["messageId"] == 110 and pushed[-1]["messageId"] == 86
    assert res["stopReason"] == "max_messages" and res["pagesFetched"] == 3 and res["newCursor"] == 110


def test_budget_limit_sets_shared_stop(monkeypatch):
    pushed = _patch_push(monkeypatch, limit_after=4)
    cfg = _cfg()

    async def run():
        async with _demo_client() as c:
            return await scan_channel(c, "demo", cfg, cursor=None)

    res = asyncio.run(run())
    assert len(pushed) == 4 and cfg.stop.is_set() and cfg.pushed == 4
    assert res["stopReason"] == "run_budget_reached"
