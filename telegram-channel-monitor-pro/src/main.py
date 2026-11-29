"""Apify Actor: Telegram Public Channel Monitor & Keyword Scraper (No Login, n8n & MCP Ready)."""
from __future__ import annotations

import asyncio
import re
from typing import Any
import httpx
from apify import Actor

from .parser import (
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


async def fetch_html(client: httpx.AsyncClient, url: str, retries: int = 3) -> str | None:
    for attempt in range(retries):
        try:
            resp = await client.get(url, follow_redirects=True)
            if resp.status_code == 200:
                return resp.text
            if resp.status_code in (429, 500, 502, 503, 504):
                await asyncio.sleep(1.5 * (attempt + 1))
                continue
            Actor.log.warning(f"Non-200 HTTP {resp.status_code} for {url}")
            return None
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            Actor.log.warning(f"Transport error ({type(exc).__name__}) on {url}, attempt {attempt + 1}/{retries}")
            if attempt + 1 < retries:
                await asyncio.sleep(1.2 * (attempt + 1))
    return None


async def main() -> None:
    async with Actor:
        inp: dict[str, Any] = await Actor.get_input() or {}

        raw_channels = inp.get("channels") or ["durov"]
        if isinstance(raw_channels, str):
            raw_channels = [raw_channels]

        channels: list[str] = []
        seen_c: set[str] = set()
        for raw in raw_channels:
            norm = normalize_channel(str(raw))
            if norm and norm.lower() not in seen_c:
                seen_c.add(norm.lower())
                channels.append(norm)

        if not channels:
            await Actor.fail(status_message="No valid Telegram public channel usernames provided in 'channels'.")
            return

        max_per_channel = max(1, min(2000, int(inp.get("maxMessagesPerChannel", 20))))
        since_message_id = inp.get("sinceMessageId")
        since_message_id = int(since_message_id) if since_message_id is not None else None
        since_dt = parse_iso_utc(inp.get("sinceDate"))
        include_keywords = [str(k).strip().lower() for k in (inp.get("includeKeywords") or []) if str(k).strip()]
        exclude_keywords = [str(k).strip().lower() for k in (inp.get("excludeKeywords") or []) if str(k).strip()]

        regex_raw = (inp.get("regexPattern") or "").strip()
        regex_compiled: re.Pattern[str] | None = None
        if regex_raw:
            try:
                regex_compiled = re.compile(regex_raw, re.IGNORECASE)
            except re.error as exc:
                await Actor.fail(status_message=f"Invalid regexPattern '{regex_raw}': {exc}")
                return

        min_views = max(0, int(inp.get("minViews", 0)))
        compact_llm_mode = bool(inp.get("compactLlmMode", False))
        max_pages = max(1, min(200, int(inp.get("maxPagesPerChannel", 25))))
        delay_sec = max(0.0, min(5.0, float(inp.get("requestDelayMs", 250)) / 1000.0))

        summary: list[dict[str, Any]] = []
        total_pushed = 0
        budget_reached = False

        headers = {
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        }

        async with httpx.AsyncClient(headers=headers, timeout=httpx.Timeout(20.0, connect=8.0)) as client:
            for channel in channels:
                if budget_reached:
                    break

                Actor.log.info(f"Scanning public Telegram channel @{channel} (max={max_per_channel})")
                seen_ids: set[int] = set()
                matched_count = 0
                scanned_count = 0
                pages_fetched = 0
                newest_id: int | None = None
                before_cursor: int | None = None
                channel_meta: dict[str, Any] = {"channel": channel}

                while pages_fetched < max_pages and matched_count < max_per_channel and not budget_reached:
                    url = (
                        f"https://t.me/s/{channel}?before={before_cursor}"
                        if before_cursor is not None
                        else f"https://t.me/s/{channel}"
                    )
                    html = await fetch_html(client, url)
                    pages_fetched += 1
                    if not html:
                        break

                    if "tgme_page_extra" in html and "tgme_widget_message" not in html and pages_fetched == 1:
                        Actor.log.warning(
                            f"Channel @{channel} has no public web preview (private group, user profile, or preview disabled)."
                        )
                        break

                    info, page_msgs, prev_before = parse_channel_page(html, channel)
                    if pages_fetched == 1:
                        channel_meta = info
                    if not page_msgs:
                        break

                    page_batch: list[dict[str, Any]] = []
                    stop_paging = False
                    new_on_page = 0

                    for msg in page_msgs:
                        mid = msg["messageId"]
                        if mid in seen_ids:
                            continue
                        seen_ids.add(mid)
                        new_on_page += 1
                        scanned_count += 1
                        if newest_id is None or mid > newest_id:
                            newest_id = mid

                        keep, stop = matches_filters(
                            msg,
                            since_message_id=since_message_id,
                            since_dt=since_dt,
                            include_keywords=include_keywords,
                            exclude_keywords=exclude_keywords,
                            regex_compiled=regex_compiled,
                            min_views=min_views,
                        )
                        if stop:
                            stop_paging = True
                            break
                        if keep:
                            page_batch.append(format_output(msg, compact_llm_mode=compact_llm_mode))
                            matched_count += 1
                            if matched_count >= max_per_channel:
                                break

                    if page_batch:
                        charge_res = await Actor.push_data(page_batch, charged_event_name="channel-message")
                        total_pushed += len(page_batch)
                        if charge_res and getattr(charge_res, "event_charge_limit_reached", False):
                            Actor.log.warning("User max charge limit reached; stopping cleanly.")
                            budget_reached = True
                            break

                    if stop_paging or new_on_page == 0 or prev_before is None or prev_before == before_cursor:
                        break
                    before_cursor = prev_before
                    if delay_sec > 0:
                        await asyncio.sleep(delay_sec)

                summary.append({
                    **channel_meta,
                    "pagesFetched": pages_fetched,
                    "messagesScanned": scanned_count,
                    "messagesMatched": matched_count,
                    "latestMessageId": newest_id,
                })
                Actor.log.info(
                    f"Finished @{channel}: matched={matched_count}, scanned={scanned_count}, latestId={newest_id}"
                )

        await Actor.set_value("SUMMARY", {"totalMessagesPushed": total_pushed, "channels": summary})
        Actor.log.info(f"Run complete. Total matching messages pushed: {total_pushed}")
