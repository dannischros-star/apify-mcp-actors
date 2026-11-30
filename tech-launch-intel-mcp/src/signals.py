"""Parsers, normalizers, and async fetchers for Tech Launch Intel MCP (HN, GitHub, HF Papers, Dev.to)."""
from __future__ import annotations

import asyncio
import re
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

VALID_SOURCES = ("hackernews", "github", "huggingface_papers", "devto", "lobsters")
SHRINK_K = 5.0


def _matches_query(text: str, query: str) -> bool:
    if not query:
        return True
    tokens = [t for t in query.lower().split() if t]
    hay = (text or "").lower()
    return all(tok in hay for tok in tokens)


def parse_hn_hit(hit: dict[str, Any]) -> dict[str, Any]:
    oid = str(hit.get("objectID") or "")
    hn_url = f"https://news.ycombinator.com/item?id={oid}" if oid else None
    url = hit.get("url") or hn_url or "https://news.ycombinator.com"
    tags = [t for t in (hit.get("_tags") or []) if isinstance(t, str) and not t.startswith("author_") and not t.startswith("story_")]
    title = str(hit.get("title") or hit.get("story_title") or "").strip()
    sig_type = "show_hn" if title.lower().startswith("show hn") else ("launch_hn" if title.lower().startswith("launch hn") else "story")
    return {
        "source": "hackernews",
        "signalType": sig_type,
        "id": oid,
        "title": title,
        "summary": (hit.get("story_text") or "")[:400] or None,
        "author": hit.get("author"),
        "score": int(hit.get("points") or 0),
        "commentCount": int(hit.get("num_comments") or 0),
        "tags": tags[:6],
        "publishedAt": hit.get("created_at"),
        "url": url,
        "discussionUrl": hn_url,
    }


def parse_github_repo(repo: dict[str, Any]) -> dict[str, Any]:
    owner = (repo.get("owner") or {}).get("login")
    topics = [t for t in (repo.get("topics") or []) if isinstance(t, str)][:6]
    lang = repo.get("language")
    if lang and lang.lower() not in [t.lower() for t in topics]:
        topics = [lang] + topics[:5]
    return {
        "source": "github",
        "signalType": "repository",
        "id": str(repo.get("id") or repo.get("full_name") or ""),
        "title": str(repo.get("full_name") or repo.get("name") or "").strip(),
        "summary": (repo.get("description") or "").strip() or None,
        "author": owner,
        "score": int(repo.get("stargazers_count") or 0),
        "commentCount": int(repo.get("open_issues_count") or 0),
        "tags": topics,
        "publishedAt": repo.get("created_at") or repo.get("pushed_at"),
        "url": str(repo.get("html_url") or ""),
        "discussionUrl": repo.get("homepage") or repo.get("html_url"),
    }


def parse_hf_paper(item: dict[str, Any]) -> dict[str, Any]:
    paper = item.get("paper") or {}
    pid = str(paper.get("id") or "")
    org = (item.get("organization") or paper.get("organization") or {}).get("name")
    authors = [
        (a.get("name") or "").strip()
        for a in (paper.get("authors") or [])[:5]
        if isinstance(a, dict) and a.get("name")
    ]
    author = org or (", ".join(authors) if authors else None)
    hf_url = f"https://huggingface.co/papers/{pid}" if pid else "https://huggingface.co/papers"
    arxiv_url = f"https://arxiv.org/abs/{pid}" if pid else hf_url
    return {
        "source": "huggingface_papers",
        "signalType": "ai_paper",
        "id": pid or str(item.get("title") or ""),
        "title": str(item.get("title") or paper.get("title") or "").strip(),
        "summary": (item.get("summary") or paper.get("summary") or "").strip()[:500] or None,
        "author": author,
        "score": int(paper.get("upvotes") or 0),
        "commentCount": int(item.get("numComments") or 0),
        "tags": [t for t in ("AI", "Paper", org) if t][:5],
        "publishedAt": item.get("publishedAt") or paper.get("publishedAt"),
        "url": arxiv_url,
        "discussionUrl": hf_url,
    }


def parse_devto_article(art: dict[str, Any]) -> dict[str, Any]:
    user = art.get("user") or {}
    tags = art.get("tag_list") or []
    if isinstance(tags, str):
        tags = [t.strip() for t in tags.split(",") if t.strip()]
    return {
        "source": "devto",
        "signalType": "article",
        "id": str(art.get("id") or ""),
        "title": str(art.get("title") or "").strip(),
        "summary": (art.get("description") or "").strip() or None,
        "author": user.get("username") or user.get("name"),
        "score": int(art.get("positive_reactions_count") or art.get("public_reactions_count") or 0),
        "commentCount": int(art.get("comments_count") or 0),
        "tags": [str(t) for t in tags[:6]],
        "publishedAt": art.get("published_timestamp") or art.get("published_at"),
        "url": str(art.get("url") or art.get("canonical_url") or ""),
        "discussionUrl": art.get("url"),
    }


def parse_lobsters_story(item: dict[str, Any]) -> dict[str, Any]:
    url = str(item.get("url") or item.get("short_id_url") or "")
    return {
        "source": "lobsters",
        "signalType": "story",
        "id": str(item.get("short_id") or ""),
        "title": str(item.get("title") or "").strip(),
        "summary": (item.get("description_plain") or "").strip()[:400] or None,
        "author": item.get("submitter_user") if isinstance(item.get("submitter_user"), str) else (item.get("submitter_user") or {}).get("username"),
        "score": int(item.get("score") or 0),
        "commentCount": int(item.get("comment_count") or 0),
        "tags": [str(t) for t in (item.get("tags") or [])][:6],
        "publishedAt": item.get("created_at"),
        "url": url or str(item.get("comments_url") or ""),
        "discussionUrl": item.get("comments_url") or item.get("short_id_url"),
    }


def canonical_url(url: str | None) -> str | None:
    """Normalize URLs so the same repo/paper/article is recognized across sources."""
    if not url:
        return None
    u = str(url).strip().lower()
    u = re.sub(r"^https?://", "", u)
    u = re.sub(r"^www\.", "", u)
    u = u.split("#", 1)[0]
    u = re.sub(r"[?&](utm_[^=&]+|ref|source)=[^&]*", "", u).rstrip("?&")
    m = re.match(r"^github\.com/([^/]+)/([^/?#]+)", u)
    if m:
        return f"github.com/{m.group(1)}/{m.group(2).removesuffix('.git')}"
    m = re.match(r"^(?:arxiv\.org/(?:abs|pdf)/|huggingface\.co/papers/)(\d{4}\.\d{4,5})", u)
    if m:
        return f"arxiv:{m.group(1)}"
    return u.rstrip("/") or None


def _age_hours(published: Any, now: datetime) -> float | None:
    if not published:
        return None
    try:
        dt = datetime.fromisoformat(str(published).replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return max(0.0, (now - dt).total_seconds() / 3600.0)


def _percentiles(values: list[float]) -> list[float]:
    """Average-rank percentile in [0, 1] (ties share a rank); a single value maps to 1.0."""
    n = len(values)
    if n == 0:
        return []
    if n == 1:
        return [1.0]
    order = sorted(range(n), key=lambda i: values[i])
    ranks = [0.0] * n
    i = 0
    while i < n:
        j = i
        while j + 1 < n and values[order[j + 1]] == values[order[i]]:
            j += 1
        avg = (i + j) / 2.0
        for k in range(i, j + 1):
            ranks[order[k]] = avg
        i = j + 1
    return [r / (n - 1) for r in ranks]


def score_signals(rows: list[dict[str, Any]], *, now: datetime | None = None) -> None:
    """Add velocityPerDay, ageHours and a per-source normalizedScore (0-100) to every row in place.

    normalizedScore = 100 * (0.6 * percentile of raw score + 0.4 * percentile of velocity), computed within each
    source, so 1,500 GitHub stars and 300 HN points are compared by how exceptional they are for their source.
    """
    now = now or datetime.now(timezone.utc)
    by_src: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        age = _age_hours(r.get("publishedAt"), now)
        r["ageHours"] = round(age, 1) if age is not None else None
        r["velocityPerDay"] = round((r.get("score") or 0) / max(age if age is not None else 24.0, 2.0) * 24.0, 2)
        by_src.setdefault(str(r.get("source")), []).append(r)
    for src_rows in by_src.values():
        n = len(src_rows)
        # Shrink toward the median for small samples so "best of 2" is not treated like "best of 50".
        shrink = lambda p: (n * p + SHRINK_K * 0.5) / (n + SHRINK_K)  # noqa: E731
        p_score = _percentiles([float(r.get("score") or 0) for r in src_rows])
        p_vel = _percentiles([float(r.get("velocityPerDay") or 0) for r in src_rows])
        for r, ps, pv in zip(src_rows, p_score, p_vel):
            r["normalizedScore"] = round(100.0 * (0.6 * shrink(ps) + 0.4 * shrink(pv)), 1)


def merge_cross_source(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Collapse the same URL seen on several sources into one signal with an `alsoOn` list and a confirmation boost."""
    groups: dict[str, list[dict[str, Any]]] = {}
    singles: list[dict[str, Any]] = []
    for r in rows:
        key = canonical_url(r.get("url"))
        if key and r.get("source") != "devto":
            groups.setdefault(key, []).append(r)
        else:
            singles.append(r)
    out: list[dict[str, Any]] = list(singles)
    for grp in groups.values():
        grp.sort(key=lambda r: (r.get("normalizedScore") or 0.0), reverse=True)
        primary = dict(grp[0])
        others = [g for g in grp[1:] if g.get("source") != primary.get("source")]
        primary["alsoOn"] = [
            {"source": g.get("source"), "score": g.get("score"), "commentCount": g.get("commentCount"),
             "discussionUrl": g.get("discussionUrl") or g.get("url")}
            for g in others
        ]
        if others and primary.get("normalizedScore") is not None:
            primary["normalizedScore"] = round(min(100.0, primary["normalizedScore"] + 10.0 * len(others)), 1)
        out.append(primary)
    for r in out:
        r.setdefault("alsoOn", [])
    return out


def filter_and_sort_signals(
    rows: list[dict[str, Any]],
    *,
    min_score: int = 0,
    sort_by: str = "score",
    max_results: int = 30,
    balance_sources: bool = False,
) -> list[dict[str, Any]]:
    seen: set[tuple[str, str]] = set()
    filtered: list[dict[str, Any]] = []
    for r in rows:
        key = (str(r.get("source")), str(r.get("id")))
        if key in seen or not r.get("title"):
            continue
        seen.add(key)
        if min_score > 0 and (r.get("score") or 0) < min_score:
            continue
        filtered.append(r)

    if sort_by == "newest":
        filtered.sort(key=lambda r: str(r.get("publishedAt") or ""), reverse=True)
    elif sort_by == "comments":
        filtered.sort(key=lambda r: (r.get("commentCount") or 0, r.get("score") or 0), reverse=True)
    elif sort_by == "velocity":
        filtered.sort(key=lambda r: (r.get("velocityPerDay") or 0.0, r.get("score") or 0), reverse=True)
    elif balance_sources:
        filtered.sort(key=lambda r: (r.get("normalizedScore") or 0.0, r.get("velocityPerDay") or 0.0), reverse=True)
    else:
        filtered.sort(key=lambda r: (r.get("score") or 0, r.get("commentCount") or 0), reverse=True)
    return filtered[:max_results]


async def _get_with_retries(
    client: httpx.AsyncClient,
    url: str,
    *,
    params: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    retries: int = 3,
) -> httpx.Response | None:
    for attempt in range(retries):
        try:
            resp = await client.get(url, params=params, headers=headers)
            if resp.status_code == 200:
                return resp
            if resp.status_code in (429, 500, 502, 503, 504) and attempt < retries - 1:
                await asyncio.sleep(1.2 * (attempt + 1))
                continue
            return resp
        except (httpx.TimeoutException, httpx.TransportError):
            if attempt < retries - 1:
                await asyncio.sleep(1.0 * (attempt + 1))
    return None


async def fetch_hackernews(
    client: httpx.AsyncClient, *, query: str, lookback_days: int, limit: int, sort_by: str
) -> tuple[list[dict[str, Any]], str | None]:
    cutoff_ts = int((datetime.now(timezone.utc) - timedelta(days=lookback_days)).timestamp())
    endpoint = (
        "https://hn.algolia.com/api/v1/search_by_date"
        if sort_by == "newest"
        else "https://hn.algolia.com/api/v1/search"
    )
    params = {
        "query": query,
        "tags": "story",
        "numericFilters": f"created_at_i>{cutoff_ts}",
        "hitsPerPage": min(max(limit, 15), 100),
    }
    resp = await _get_with_retries(client, endpoint, params=params)
    if resp is None:
        return [], "network_error"
    if resp.status_code != 200:
        return [], f"http_{resp.status_code}"
    hits = resp.json().get("hits") or []
    return [parse_hn_hit(h) for h in hits if isinstance(h, dict)], None


async def fetch_github(
    client: httpx.AsyncClient,
    *,
    query: str,
    lookback_days: int,
    language: str,
    limit: int,
    sort_by: str,
    token: str,
) -> tuple[list[dict[str, Any]], str | None]:
    since = (datetime.now(timezone.utc) - timedelta(days=lookback_days)).strftime("%Y-%m-%d")
    q_parts = [query] if query else ["stars:>50"]
    q_parts.append(f"created:>={since}")
    if language:
        q_parts.append(f"language:{language}")
    params = {
        "q": " ".join(q_parts),
        "sort": "updated" if sort_by == "newest" else "stars",
        "order": "desc",
        "per_page": min(max(limit, 15), 100),
    }
    extra_headers = {"Accept": "application/vnd.github+json"}
    if token:
        extra_headers["Authorization"] = f"Bearer {token}"
    resp = await _get_with_retries(
        client, "https://api.github.com/search/repositories", params=params, headers=extra_headers
    )
    if resp is None:
        return [], "network_error"
    if resp.status_code != 200:
        return [], f"http_{resp.status_code}"
    items = resp.json().get("items") or []
    return [parse_github_repo(it) for it in items if isinstance(it, dict)], None


async def fetch_huggingface_papers(
    client: httpx.AsyncClient, *, query: str, limit: int, lookback_days: int = 1
) -> tuple[list[dict[str, Any]], str | None]:
    """Query -> HF paper search (filtered to the lookback window); no query -> Daily Papers for each recent day."""
    searched: list[dict[str, Any]] = []
    if query:
        resp = await _get_with_retries(client, "https://huggingface.co/api/papers/search", params={"q": query})
        if resp is not None and resp.status_code == 200 and isinstance(resp.json(), list):
            parsed = [parse_hf_paper(it) for it in resp.json() if isinstance(it, dict)]
            now = datetime.now(timezone.utc)
            searched = [r for r in parsed if (_age_hours(r.get("publishedAt"), now) or 1e9) <= lookback_days * 24]
    days = [(datetime.now(timezone.utc) - timedelta(days=d)).strftime("%Y-%m-%d") for d in range(min(max(lookback_days, 1), 7))]
    resps = await asyncio.gather(
        *(_get_with_retries(client, "https://huggingface.co/api/daily_papers", params={"date": d, "limit": 100}) for d in days),
        return_exceptions=True,
    )
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    errors = 0
    for resp in resps:
        if isinstance(resp, BaseException) or resp is None or resp.status_code != 200:
            errors += 1
            continue
        items = resp.json()
        for it in items if isinstance(items, list) else []:
            if isinstance(it, dict):
                rec = parse_hf_paper(it)
                if rec["id"] not in seen:
                    seen.add(rec["id"])
                    out.append(rec)
    out = [r for r in out if (_age_hours(r.get("publishedAt"), datetime.now(timezone.utc)) or 0) <= max(lookback_days, 1) * 24 + 48]
    if query:
        out = [r for r in out if _matches_query(f"{r['title']} {r.get('summary') or ''}", query)]
        known = {r["id"] for r in out}
        out += [r for r in searched if r["id"] not in known]
    if not out and errors:
        return [], "network_error"
    return out[: max(limit, 15)] if query else out, None


async def fetch_lobsters(
    client: httpx.AsyncClient, *, query: str, lookback_days: int, limit: int
) -> tuple[list[dict[str, Any]], str | None]:
    resps = await asyncio.gather(
        _get_with_retries(client, "https://lobste.rs/hottest.json"),
        _get_with_retries(client, "https://lobste.rs/newest.json"),
        return_exceptions=True,
    )
    now = datetime.now(timezone.utc)
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for resp in resps:
        if isinstance(resp, BaseException) or resp is None or resp.status_code != 200:
            continue
        data = resp.json()
        for it in data if isinstance(data, list) else []:
            if not isinstance(it, dict):
                continue
            rec = parse_lobsters_story(it)
            if rec["id"] in seen:
                continue
            seen.add(rec["id"])
            age = _age_hours(rec.get("publishedAt"), now)
            if age is not None and age > lookback_days * 24:
                continue
            if query and not _matches_query(f"{rec['title']} {' '.join(rec.get('tags') or [])}", query):
                continue
            out.append(rec)
    if not out and all(isinstance(r, BaseException) or r is None or getattr(r, "status_code", 0) != 200 for r in resps):
        return [], "network_error"
    return out[: max(limit, 15)], None


async def fetch_devto(
    client: httpx.AsyncClient, *, query: str, tag: str, lookback_days: int, limit: int
) -> tuple[list[dict[str, Any]], str | None]:
    params: dict[str, Any] = {
        "per_page": min(max(limit * 2, 30), 100),
        "top": max(1, min(lookback_days, 365)),
    }
    if tag:
        params["tag"] = tag.lower().strip()
    resp = await _get_with_retries(client, "https://dev.to/api/articles", params=params)
    if resp is None:
        return [], "network_error"
    if resp.status_code != 200:
        return [], f"http_{resp.status_code}"
    items = resp.json()
    if not isinstance(items, list):
        return [], "unexpected_payload"
    parsed = [parse_devto_article(it) for it in items if isinstance(it, dict)]
    if query:
        parsed = [
            r
            for r in parsed
            if _matches_query(f"{r['title']} {r.get('summary') or ''} {' '.join(r.get('tags') or [])}", query)
        ]
    return parsed, None
