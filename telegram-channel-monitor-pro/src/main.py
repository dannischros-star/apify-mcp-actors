"""Apify Actor: Telegram Public Channel Monitor & Keyword Scraper (No Login, n8n & MCP Ready).

v1.1: persistent per-channel cursors in a named key-value store (scheduled runs never re-charge old posts),
bounded parallel channel scanning, whole-word keyword matching and per-channel stop reasons.
"""
from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

import httpx
from apify import Actor

from .parser import (
    compile_keywords,
    format_output,
    matches_filters,
    normalize_channel,
    parse_channel_page,
    parse_iso_utc,
)

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
DEFAULT_STATE_STORE = "telegram-monitor-state"


def sanitize_store_name(raw: Any) -> str:
    """Apify storage names allow a-z, 0-9 and '-' (max 63 chars)."""
    s = re.sub(r"[^a-z0-9-]+", "-", str(raw or "").strip().lower()).strip("-")
    s = re.sub(r"-{2,}", "-", s)[:63].strip("-")
    return s or DEFAULT_STATE_STORE


def cursor_key(channel: str) -> str:
    return f"cursor-{channel.lower()}"


@dataclass
class RunConfig:
    max_per_channel: int
    max_pages: int
    delay_sec: float
    since_message_id: int | None
    since_dt: datetime | None
    include_kw: list
    exclude_kw: list
    regex: re.Pattern[str] | None
    min_views: int
    compact: bool
    stop: asyncio.Event = field(default_factory=asyncio.Event)
    pushed: int = 0


async def fetch_html(client: httpx.AsyncClient, url: str, retries: int = 3) -> str | None:
    for attempt in range(retries):
        try:
            resp = await client.get(url, follow_redirects=True)
            if resp.status_code == 200:
                return resp.text
            if resp.status_code in (429, 500, 502, 503, 504):
                retry_after = resp.headers.get("retry-after", "")
                wait = float(retry_after) if retry_after.isdigit() else 1.5 * (attempt + 1)
                await asyncio.sleep(min(wait, 10.0))
                continue
            Actor.log.warning(f"Non-200 HTTP {resp.status_code} for {url}")
            return None
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            Actor.log.warning(f"Transport error ({type(exc).__name__}) on {url}, attempt {attempt + 1}/{retries}")
            if attempt + 1 < retries:
                await asyncio.sleep(1.2 * (attempt + 1))
    return None


async def scan_channel(
    client: httpx.AsyncClient,
    channel: str,
    cfg: RunConfig,
    cursor: int | None,
) -> dict[str, Any]:
    """Scan one channel newest -> oldest until the cursor/sinceDate/limits; push matches page by page."""
    floor = max(v for v in (cfg.since_message_id, cursor, 0) if v is not None) or None
    seen_ids: set[int] = set()
    matched = scanned = pages = 0
    newest_id: int | None = None
    before: int | None = None
    meta: dict[str, Any] = {"channel": channel}
    stop_reason = "no_more_pages"
    first_page_ok = False

    while True:
        if cfg.stop.is_set():
            stop_reason = "run_budget_reached"
            break
        if pages >= cfg.max_pages:
            stop_reason = "max_pages"
            break
        if matched >= cfg.max_per_channel:
            stop_reason = "max_messages"
            break
        url = f"https://t.me/s/{channel}?before={before}" if before is not None else f"https://t.me/s/{channel}"
        html = await fetch_html(client, url)
        pages += 1
        if not html:
            stop_reason = "fetch_error"
            break
        if pages == 1 and "tgme_widget_message" not in html:
            stop_reason = "no_public_preview"
            Actor.log.warning(
                f"@{channel} has no public web preview (private group, user profile, or preview disabled)."
            )
            break
        info, page_msgs, prev_before = parse_channel_page(html, channel)
        if pages == 1:
            meta = info
            first_page_ok = True
        if not page_msgs:
            break

        batch: list[dict[str, Any]] = []
        stop_paging = False
        new_on_page = 0
        for msg in page_msgs:
            mid = msg["messageId"]
            if mid in seen_ids:
                continue
            seen_ids.add(mid)
            new_on_page += 1
            if floor is not None and mid <= floor:
                stop_paging = True
                stop_reason = "cursor_reached" if cursor and mid <= cursor else "since_message_id"
                break
            scanned += 1
            if newest_id is None or mid > newest_id:
                newest_id = mid
            keep, stop = matches_filters(
                msg,
                since_message_id=None,
                since_dt=cfg.since_dt,
                include_keywords=cfg.include_kw,
                exclude_keywords=cfg.exclude_kw,
                regex_compiled=cfg.regex,
                min_views=cfg.min_views,
            )
            if stop:
                stop_paging = True
                stop_reason = "since_date"
                break
            if keep:
                batch.append(format_output(msg, compact_llm_mode=cfg.compact))
                matched += 1
                if matched >= cfg.max_per_channel:
                    break

        if batch:
            res = await Actor.push_data(batch, charged_event_name="channel-message")
            charged = len(batch)
            if res is not None and getattr(res, "event_charge_limit_reached", False):
                charged = int(getattr(res, "charged_count", charged) or 0)
                cfg.stop.set()
                Actor.log.warning("Maximum cost per run reached; stopping all channels cleanly.")
            cfg.pushed += charged

        if stop_paging or new_on_page == 0 or prev_before is None or prev_before == before:
            break
        before = prev_before
        if cfg.delay_sec > 0:
            await asyncio.sleep(cfg.delay_sec)

    new_cursor = max(v for v in (cursor, newest_id, 0) if v is not None) or None
    return {
        **meta,
        "pagesFetched": pages,
        "messagesScanned": scanned,
        "messagesMatched": matched,
        "latestMessageId": newest_id,
        "previousCursor": cursor,
        "newCursor": new_cursor,
        "stopReason": stop_reason,
        "_firstPageOk": first_page_ok,
    }


def _int(val: Any, default: int) -> int:
    try:
        return int(val)
    except (TypeError, ValueError):
        return default


async def main() -> None:
    async with Actor:
        inp: dict[str, Any] = await Actor.get_input() or {}

        raw_channels = inp.get("channels") or ["durov"]
        if isinstance(raw_channels, str):
            raw_channels = [raw_channels]
        channels: list[str] = []
        seen_c: set[str] = set()
        invalid: list[str] = []
        for raw in raw_channels:
            norm = normalize_channel(str(raw))
            if norm and norm.lower() not in seen_c:
                seen_c.add(norm.lower())
                channels.append(norm)
            elif not norm:
                invalid.append(str(raw))
        if invalid:
            Actor.log.warning(f"Skipping invalid channel entries: {invalid[:10]}")
        if not channels:
            await Actor.fail(status_message="No valid Telegram public channel usernames provided in 'channels'.")
            return

        regex_raw = (inp.get("regexPattern") or "").strip()
        regex_compiled: re.Pattern[str] | None = None
        if regex_raw:
            try:
                regex_compiled = re.compile(regex_raw, re.IGNORECASE)
            except re.error as exc:
                await Actor.fail(status_message=f"Invalid regexPattern '{regex_raw}': {exc}")
                return

        kw_mode = "substring" if str(inp.get("keywordMatch") or "word").lower() == "substring" else "word"
        since_mid = inp.get("sinceMessageId")
        cfg = RunConfig(
            max_per_channel=max(1, min(2000, _int(inp.get("maxMessagesPerChannel"), 20))),
            max_pages=max(1, min(200, _int(inp.get("maxPagesPerChannel"), 25))),
            delay_sec=max(0.0, min(5.0, _int(inp.get("requestDelayMs"), 250) / 1000.0)),
            since_message_id=_int(since_mid, 0) if since_mid not in (None, "") else None,
            since_dt=parse_iso_utc(inp.get("sinceDate")),
            include_kw=compile_keywords(inp.get("includeKeywords") or [], kw_mode),
            exclude_kw=compile_keywords(inp.get("excludeKeywords") or [], kw_mode),
            regex=regex_compiled,
            min_views=max(0, _int(inp.get("minViews"), 0)),
            compact=bool(inp.get("compactLlmMode", False)),
        )
        concurrency = max(1, min(10, _int(inp.get("channelConcurrency"), 4)))

        incremental = bool(inp.get("incrementalMode", False))
        store_name = sanitize_store_name(inp.get("stateStoreName") or DEFAULT_STATE_STORE)
        state_store = await Actor.open_key_value_store(name=store_name) if incremental else None
        cursors: dict[str, int | None] = {}
        if state_store is not None:
            for ch in channels:
                rec = await state_store.get_value(cursor_key(ch))
                cursors[ch] = _int(rec.get("lastMessageId"), 0) or None if isinstance(rec, dict) else None
            Actor.log.info(
                f"Incremental mode: state store '{store_name}', cursors found for "
                f"{sum(1 for v in cursors.values() if v)} of {len(channels)} channels"
            )

        headers = {
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        }
        sem = asyncio.Semaphore(concurrency)
        summaries: list[dict[str, Any]] = []

        async with httpx.AsyncClient(headers=headers, timeout=httpx.Timeout(20.0, connect=8.0)) as client:

            async def run_one(ch: str) -> None:
                async with sem:
                    if cfg.stop.is_set():
                        summaries.append({"channel": ch, "stopReason": "run_budget_reached", "messagesMatched": 0})
                        return
                    Actor.log.info(f"Scanning @{ch} (max={cfg.max_per_channel}, cursor={cursors.get(ch)})")
                    try:
                        result = await scan_channel(client, ch, cfg, cursors.get(ch))
                    except Exception as exc:  # noqa: BLE001 - one bad channel must not kill the monitor
                        Actor.log.exception(f"@{ch} failed: {type(exc).__name__}")
                        summaries.append({"channel": ch, "stopReason": "error", "error": type(exc).__name__})
                        return
                    if state_store is not None and result.get("_firstPageOk") and result.get("newCursor"):
                        await state_store.set_value(
                            cursor_key(ch),
                            {
                                "channel": ch,
                                "lastMessageId": result["newCursor"],
                                "updatedAt": datetime.now(timezone.utc).isoformat(),
                            },
                        )
                    result.pop("_firstPageOk", None)
                    summaries.append(result)
                    Actor.log.info(
                        f"@{ch}: matched={result['messagesMatched']} scanned={result['messagesScanned']} "
                        f"stop={result['stopReason']} cursor={result['previousCursor']}->{result['newCursor']}"
                    )

            await asyncio.gather(*(run_one(ch) for ch in channels))

        order = {ch.lower(): i for i, ch in enumerate(channels)}
        summaries.sort(key=lambda s: order.get(str(s.get("channel", "")).lower(), 10**6))
        await Actor.set_value(
            "SUMMARY",
            {
                "totalMessagesPushed": cfg.pushed,
                "incrementalMode": incremental,
                "stateStoreName": store_name if incremental else None,
                "keywordMatch": kw_mode,
                "channels": summaries,
            },
        )
        await Actor.set_status_message(
            f"{cfg.pushed} new matching posts from {len(channels)} channel(s)"
            + (" (incremental)" if incremental else "")
        )
        Actor.log.info(f"Run complete. Total matching messages pushed: {cfg.pushed}")
