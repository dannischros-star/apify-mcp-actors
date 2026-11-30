"""Pure HTML parser and deterministic pre-filters for Telegram public web previews (t.me/s/)."""
from __future__ import annotations

from datetime import datetime, timezone
import re
from typing import Any
from urllib.parse import urlparse
from bs4 import BeautifulSoup


_HANDLE_RE = re.compile(r"^[A-Za-z0-9_]{3,64}$")
_COMPACT_NUM_RE = re.compile(r"^\s*([0-9]+(?:\.[0-9]+)?)\s*([KMBkmb])?\s*$")


def normalize_channel(raw: str) -> str | None:
    """Normalize '@durov', 'https://t.me/s/durov', or 'durov' into clean handle 'durov'."""
    if not isinstance(raw, str):
        return None
    s = raw.strip()
    if not s:
        return None
    if s.startswith(("http://", "https://")):
        parsed = urlparse(s)
        parts = [p for p in parsed.path.split("/") if p]
        if not parts:
            return None
        handle = parts[1] if parts[0].lower() == "s" and len(parts) > 1 else parts[0]
    else:
        handle = s.lstrip("@").split("/")[0]
        if handle.lower() == "t.me":
            parts = [p for p in s.split("/") if p]
            handle = parts[2] if len(parts) > 2 and parts[1].lower() == "s" else (parts[1] if len(parts) > 1 else "")
    handle = handle.strip().lstrip("@")
    return handle if _HANDLE_RE.match(handle) else None


def parse_compact_number(raw: str | None) -> int | None:
    """Parse Telegram compact counts like '647K', '9.85M', '1 234', or '12.3K' into int."""
    if not raw:
        return None
    cleaned = raw.replace(",", "").replace(" ", "").strip()
    m = _COMPACT_NUM_RE.match(cleaned)
    if not m:
        digits = re.sub(r"[^0-9]", "", cleaned)
        return int(digits) if digits else None
    val = float(m.group(1))
    suffix = (m.group(2) or "").upper()
    mult = {"K": 1_000, "M": 1_000_000, "B": 1_000_000_000}.get(suffix, 1)
    return int(round(val * mult))


def parse_iso_utc(raw: str | None) -> datetime | None:
    if not raw or not isinstance(raw, str):
        return None
    s = raw.strip()
    if not s:
        return None
    if len(s) == 10 and s[4] == "-" and s[7] == "-":
        s = s + "T00:00:00+00:00"
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def parse_channel_page(html: str, channel: str) -> tuple[dict[str, Any], list[dict[str, Any]], int | None]:
    """Parse one t.me/s/<channel> page into (channel_info, messages_newest_first, prev_before_id)."""
    soup = BeautifulSoup(html, "lxml")

    title_el = soup.select_one(".tgme_channel_info_header_title")
    desc_el = soup.select_one(".tgme_channel_info_description")
    subs_el = None
    for counter in soup.select(".tgme_channel_info_counter"):
        label = (counter.select_one(".counter_type") or counter).get_text(" ", strip=True).lower()
        val_el = counter.select_one(".counter_value")
        if val_el and ("subscriber" in label or "member" in label):
            subs_el = val_el
            break
    if subs_el is None:
        subs_el = soup.select_one(".tgme_channel_info_counter .counter_value")

    channel_info = {
        "channel": channel,
        "channelTitle": title_el.get_text(" ", strip=True) if title_el else channel,
        "channelSubscribers": parse_compact_number(subs_el.get_text(" ", strip=True)) if subs_el else None,
        "channelDescription": desc_el.get_text(" ", strip=True) if desc_el else None,
        "channelUrl": f"https://t.me/s/{channel}",
    }

    prev_before: int | None = None
    prev_el = soup.select_one("a.tme_messages_more[data-before]")
    if prev_el:
        try:
            prev_before = int(prev_el["data-before"])
        except (ValueError, KeyError, TypeError):
            prev_before = None

    messages: list[dict[str, Any]] = []
    for msg_el in soup.select(".tgme_widget_message_wrap .tgme_widget_message"):
        data_post = msg_el.get("data-post") or ""
        if "/" not in data_post:
            continue
        post_chan, msg_id_str = data_post.rsplit("/", 1)
        try:
            msg_id = int(msg_id_str)
        except ValueError:
            continue

        text_el = msg_el.select_one(".tgme_widget_message_text")
        if text_el:
            for br in text_el.find_all("br"):
                br.replace_with("\n")
            text = text_el.get_text("", strip=False).strip()
        else:
            text = ""

        time_el = msg_el.select_one("time.time")
        published_at = time_el.get("datetime") if time_el else None

        views_el = msg_el.select_one(".tgme_widget_message_views")
        views = parse_compact_number(views_el.get_text(" ", strip=True)) if views_el else None

        fwd_el = msg_el.select_one(".tgme_widget_message_forwarded_from_name")
        forwarded_from = fwd_el.get_text(" ", strip=True) if fwd_el else None

        reply_el = msg_el.select_one("a.tgme_widget_message_reply")
        reply_to_url = reply_el.get("href") if reply_el else None

        reactions: list[dict[str, Any]] = []
        total_reactions = 0
        for r_el in msg_el.select(".tgme_reaction"):
            r_text = r_el.get_text(" ", strip=True)
            cnt = parse_compact_number(re.sub(r"[^0-9.KMBkmb]", "", r_text))
            emoji_el = r_el.select_one("i.emoji")
            emoji = emoji_el.get_text(strip=True) if emoji_el else ""
            if cnt is not None:
                total_reactions += cnt
                reactions.append({"emoji": emoji or "reaction", "count": cnt})

        media_types: list[str] = []
        if msg_el.select_one(".tgme_widget_message_photo_wrap"):
            media_types.append("photo")
        if msg_el.select_one(".tgme_widget_message_video_player, .tgme_widget_message_roundvideo_player"):
            media_types.append("video")
        if msg_el.select_one(".tgme_widget_message_document_wrap"):
            media_types.append("document")
        if msg_el.select_one(".tgme_widget_message_voice_player"):
            media_types.append("voice")
        if msg_el.select_one(".tgme_widget_message_poll"):
            media_types.append("poll")
        if msg_el.select_one(".tgme_widget_message_link_preview"):
            media_types.append("link_preview")

        links: list[str] = []
        if text_el:
            for a in text_el.select("a[href]"):
                href = a.get("href", "").strip()
                if href.startswith(("http://", "https://")) and href not in links:
                    links.append(href)

        hashtags = sorted(set(re.findall(r"#[\w\u4e00-\u9fff]+", text)))
        mentions = sorted(set(re.findall(r"@[A-Za-z0-9_]{3,64}", text)))

        messages.append({
            "channel": post_chan or channel,
            "channelTitle": channel_info["channelTitle"],
            "channelSubscribers": channel_info["channelSubscribers"],
            "messageId": msg_id,
            "url": f"https://t.me/{post_chan or channel}/{msg_id}",
            "publishedAt": published_at,
            "text": text,
            "views": views,
            "totalReactions": total_reactions,
            "reactions": reactions,
            "mediaTypes": media_types,
            "forwardedFrom": forwarded_from,
            "replyToUrl": reply_to_url,
            "hashtags": hashtags,
            "mentions": mentions,
            "links": links,
        })

    # Telegram renders oldest->newest in DOM; reverse so callers iterate newest->oldest cleanly.
    messages.sort(key=lambda x: x["messageId"], reverse=True)
    if prev_before is None and messages:
        oldest_id = messages[-1]["messageId"]
        if oldest_id > 1:
            prev_before = oldest_id
    return channel_info, messages, prev_before


_ASCII_WORD = re.compile(r"^[A-Za-z0-9_$#@.+-]+$")


def compile_keywords(keywords: list[str] | None, mode: str = "word") -> list[tuple[str, re.Pattern[str]]]:
    """Compile keywords into case-insensitive patterns.

    mode="word" (default): ASCII keywords match whole words/tokens only, so "AI" does not fire on "said" and
    "SOL" does not fire on "solution"; keywords containing CJK or other non-ASCII text fall back to substring
    matching because those scripts have no word boundaries. mode="substring" restores plain substring matching.
    """
    out: list[tuple[str, re.Pattern[str]]] = []
    for raw in keywords or []:
        kw = str(raw).strip()
        if not kw:
            continue
        if mode != "substring" and _ASCII_WORD.match(kw):
            pat = re.compile(r"(?<![A-Za-z0-9_])" + re.escape(kw) + r"(?![A-Za-z0-9_])", re.IGNORECASE)
        else:
            pat = re.compile(re.escape(kw), re.IGNORECASE)
        out.append((kw, pat))
    return out


def find_keywords(text: str, compiled: list[tuple[str, re.Pattern[str]]]) -> list[str]:
    return [kw for kw, pat in compiled if pat.search(text or "")]


def matches_filters(
    msg: dict[str, Any],
    *,
    since_message_id: int | None = None,
    since_dt: datetime | None = None,
    include_keywords: list[str] | list[tuple[str, re.Pattern[str]]] | None = None,
    exclude_keywords: list[str] | list[tuple[str, re.Pattern[str]]] | None = None,
    regex_compiled: re.Pattern[str] | None = None,
    min_views: int = 0,
) -> tuple[bool, bool]:
    """Return (keep_message, stop_pagination). stop_pagination=True when older than cursor.

    Keyword lists may be plain strings (compiled with whole-word semantics) or pre-compiled pairs.
    """
    if since_message_id is not None and msg["messageId"] <= since_message_id:
        return False, True

    if since_dt is not None:
        msg_dt = parse_iso_utc(msg.get("publishedAt"))
        if msg_dt is not None and msg_dt < since_dt:
            return False, True

    if min_views > 0:
        v = msg.get("views")
        if v is None or v < min_views:
            return False, False

    text = msg.get("text") or ""
    if include_keywords:
        inc = include_keywords if isinstance(include_keywords[0], tuple) else compile_keywords(include_keywords)  # type: ignore[arg-type]
        hits = find_keywords(text, inc)  # type: ignore[arg-type]
        if not hits:
            return False, False
        msg["matchedKeywords"] = hits
    if exclude_keywords:
        exc = exclude_keywords if isinstance(exclude_keywords[0], tuple) else compile_keywords(exclude_keywords)  # type: ignore[arg-type]
        if find_keywords(text, exc):  # type: ignore[arg-type]
            return False, False
    if regex_compiled is not None:
        if not regex_compiled.search(msg.get("text") or ""):
            return False, False

    return True, False


def format_output(msg: dict[str, Any], *, compact_llm_mode: bool = False) -> dict[str, Any]:
    if not compact_llm_mode:
        return msg
    out = {
        "channel": msg["channel"],
        "messageId": msg["messageId"],
        "publishedAt": msg["publishedAt"],
        "views": msg["views"],
        "totalReactions": msg["totalReactions"],
        "text": msg["text"],
        "url": msg["url"],
        "mediaTypes": msg["mediaTypes"],
        "forwardedFrom": msg["forwardedFrom"],
    }
    if msg.get("matchedKeywords"):
        out["matchedKeywords"] = msg["matchedKeywords"]
    return out
