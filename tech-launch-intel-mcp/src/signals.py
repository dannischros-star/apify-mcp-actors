"""Parsers, normalizers, and async fetchers for Tech Launch Intel MCP (HN, GitHub, HF Papers, Dev.to)."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

VALID_SOURCES = ("hackernews", "github", "huggingface_papers", "devto")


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


def filter_and_sort_signals(
    rows: list[dict[str, Any]],
    *,
    min_score: int = 0,
    sort_by: str = "score",
    max_results: int = 30,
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
    client: httpx.AsyncClient, *, query: str, limit: int
) -> tuple[list[dict[str, Any]], str | None]:
    resp = await _get_with_retries(
        client, "https://huggingface.co/api/daily_papers", params={"limit": min(max(limit * 2, 30), 100)}
    )
    if resp is None:
        return [], "network_error"
    if resp.status_code != 200:
        return [], f"http_{resp.status_code}"
    items = resp.json()
    if not isinstance(items, list):
        return [], "unexpected_payload"
    parsed = [parse_hf_paper(it) for it in items if isinstance(it, dict)]
    if query:
        matched = [r for r in parsed if _matches_query(f"{r['title']} {r.get('summary') or ''}", query)]
        return matched, None
    return parsed, None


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
