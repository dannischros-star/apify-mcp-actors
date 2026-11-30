"""Apify Actor: Academic Research Paper Search & Citations API (MCP Ready).

Design goals: hard time budget (slow sources are cancelled, partial results are returned), cross-source
Reciprocal Rank Fusion relevance, free OpenAlex single-record enrichment, and offline APA/BibTeX citations.
"""
from __future__ import annotations

import asyncio
import time
from typing import Any

import httpx
from apify import Actor

from .citations import add_citations
from .providers import (
    VALID_SOURCES,
    Deadline,
    clean_doi,
    enrich_with_openalex,
    fetch_arxiv,
    fetch_crossref,
    fetch_europepmc,
    fetch_openalex,
    fetch_pubmed,
    filter_and_sort,
    merge_and_deduplicate,
)

DEFAULT_SOURCES = ["openalex", "arxiv", "pubmed", "crossref"]
COMPACT_FIELDS = (
    "title", "authors", "year", "venue", "citations", "isOpenAccess", "pdfUrl", "doi", "url",
    "abstract", "citationApa", "relevanceScore",
)
OUTPUT_ORDER = (
    "title", "authors", "authorCount", "year", "publishedDate", "venue", "type", "doi", "arxivId", "pmid",
    "openalexId", "citations", "isOpenAccess", "oaStatus", "pdfUrl", "url", "abstract", "topics", "sources",
    "relevanceScore", "citationKey", "citationApa", "bibtex", "volume", "issue", "pages",
)


def _int_or_none(val: Any) -> int | None:
    if val is None or val == "":
        return None
    try:
        return int(val)
    except (TypeError, ValueError):
        return None


def shape_output(rec: dict[str, Any], *, compact: bool, include_citations: bool) -> dict[str, Any]:
    if compact:
        out = {k: rec.get(k) for k in COMPACT_FIELDS if k != "citationApa" or include_citations}
        authors = list(rec.get("authors") or [])
        out["authors"] = authors[:6] + (["et al."] if len(authors) > 6 or (rec.get("authorCount") or 0) > 6 else [])
        abstract = rec.get("abstract") or ""
        out["abstract"] = (abstract[:600].rsplit(" ", 1)[0] + " …") if len(abstract) > 600 else (abstract or None)
        return out
    out = {k: rec.get(k) for k in OUTPUT_ORDER}
    if not include_citations:
        for k in ("citationKey", "citationApa", "bibtex"):
            out.pop(k, None)
    out["authors"] = list(rec.get("authors") or [])
    out["topics"] = list(rec.get("topics") or [])
    out["sources"] = list(rec.get("sources") or [])
    return out


async def main() -> None:
    async with Actor:
        t_start = time.monotonic()
        inp: dict[str, Any] = await Actor.get_input() or {}
        query = str(inp.get("query") or "").strip()
        doi = clean_doi(inp.get("doi"))
        if not query and not doi:
            query = "large language model agents"

        raw_sources = inp.get("sources") or DEFAULT_SOURCES
        sources = list(dict.fromkeys(
            str(s).strip().lower() for s in raw_sources if str(s).strip().lower() in VALID_SOURCES
        )) or list(DEFAULT_SOURCES)
        if doi:
            sources = [s for s in sources if s in ("openalex", "crossref")] or ["openalex", "crossref"]

        max_results = max(1, min(_int_or_none(inp.get("maxResults")) or 20, 200))
        year_from = _int_or_none(inp.get("yearFrom"))
        year_to = _int_or_none(inp.get("yearTo"))
        open_access_only = bool(inp.get("openAccessOnly", False))
        min_citations = max(0, _int_or_none(inp.get("minCitations")) or 0)
        sort_by = str(inp.get("sortBy") or "relevance").strip().lower()
        if sort_by not in ("relevance", "citations", "newest"):
            sort_by = "relevance"
        api_key = str(inp.get("openalexApiKey") or "").strip()
        email = str(inp.get("contactEmail") or "").strip() or "apify-academic-mcp@example.org"
        budget = float(inp.get("timeBudgetSec") or 6)
        budget = max(3.0, min(budget, 60.0))
        include_citations = bool(inp.get("includeCitations", True))
        enrich = bool(inp.get("enrichWithOpenAlex", True))
        compact = bool(inp.get("compactLlmMode", False))

        per_source = max(10, min(max_results, 60))
        deadline = Deadline(budget)
        search_deadline = Deadline(budget * 0.72)
        headers = {
            "User-Agent": f"AcademicResearchMCPPro/1.1 (+https://apify.com/topaz_anemone/academic-research-mcp-pro; mailto:{email})",
            "Accept": "application/json, application/xml, text/xml;q=0.9",
        }
        Actor.log.info(
            f"Searching sources={sources} query={query!r} doi={doi!r} maxResults={max_results} budget={budget:.0f}s"
        )

        source_stats: dict[str, Any] = {}
        raw_records: list[dict[str, Any]] = []
        enrich_stats: dict[str, Any] = {"candidates": 0, "enriched": 0, "skipped": not enrich}

        async with httpx.AsyncClient(
            headers=headers,
            timeout=httpx.Timeout(12.0, connect=6.0),
            follow_redirects=True,
            limits=httpx.Limits(max_connections=24, max_keepalive_connections=12),
        ) as client:
            factories = {
                "openalex": lambda: fetch_openalex(
                    client, query=query, doi=doi, per_source=per_source, year_from=year_from, year_to=year_to,
                    open_access_only=open_access_only, sort_by=sort_by, api_key=api_key, email=email,
                    deadline=search_deadline,
                ),
                "arxiv": lambda: fetch_arxiv(
                    client, query=query, per_source=per_source, sort_by=sort_by, deadline=search_deadline
                ),
                "pubmed": lambda: fetch_pubmed(
                    client, query=query, per_source=per_source, year_from=year_from, year_to=year_to,
                    sort_by=sort_by, deadline=search_deadline, email=email,
                ),
                "crossref": lambda: fetch_crossref(
                    client, query=query, doi=doi, per_source=per_source, year_from=year_from, year_to=year_to,
                    sort_by=sort_by, email=email, deadline=search_deadline,
                ),
                "europepmc": lambda: fetch_europepmc(
                    client, query=query, per_source=per_source, open_access_only=open_access_only,
                    sort_by=sort_by, deadline=search_deadline,
                ),
            }
            started: dict[str, float] = {}
            finished: dict[str, float] = {}
            task_to_src: dict[asyncio.Task, str] = {}

            async def timed(src: str):
                try:
                    return await factories[src]()
                finally:
                    finished[src] = time.monotonic()

            for src in sources:
                started[src] = time.monotonic()
                task_to_src[asyncio.create_task(timed(src))] = src

            done, pending = await asyncio.wait(task_to_src.keys(), timeout=max(1.0, search_deadline.remaining()))
            for task in pending:
                task.cancel()
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)

            for task, src in task_to_src.items():
                latency_ms = int((finished.get(src, time.monotonic()) - started[src]) * 1000)
                if task in pending:
                    source_stats[src] = {"fetched": 0, "status": "timeout", "latencyMs": latency_ms}
                    Actor.log.warning(f"Source {src} exceeded the time budget and was skipped")
                    continue
                exc = task.exception()
                if exc is not None:
                    source_stats[src] = {"fetched": 0, "status": "error", "error": type(exc).__name__, "latencyMs": latency_ms}
                    Actor.log.warning(f"Source {src} raised {type(exc).__name__}")
                    continue
                rows, err = task.result()
                for rank, row in enumerate(rows):
                    row["_rank"] = rank
                source_stats[src] = {"fetched": len(rows), "status": "ok" if not err else "warning", "error": err, "latencyMs": latency_ms}
                if err == "quota_exhausted":
                    Actor.log.warning(
                        "OpenAlex search quota for this shared IP is used up today; results come from the other "
                        "sources. Add a free OpenAlex API key (openalex.org/settings/api) in 'openalexApiKey' for "
                        "your own daily budget."
                    )
                elif err:
                    Actor.log.warning(f"Source {src} returned warning: {err}")
                raw_records.extend(rows)

            merged = merge_and_deduplicate(raw_records)
            merged.sort(key=lambda r: r.get("_rrf") or 0.0, reverse=True)

            if enrich and merged and not deadline.expired():
                pool = merged[: min(len(merged), 80 if sort_by == "citations" else max(max_results + 10, max_results * 2))]
                t_enrich = time.monotonic()
                enrich_stats = await enrich_with_openalex(client, pool, deadline=deadline, api_key=api_key)
                enrich_stats["latencyMs"] = int((time.monotonic() - t_enrich) * 1000)

        final_rows = filter_and_sort(
            merged,
            year_from=year_from,
            year_to=year_to,
            open_access_only=open_access_only,
            min_citations=min_citations,
            sort_by=sort_by,
            max_results=max_results,
            query=query if not doi else "",
            # Citation/date sorts must not let mega-cited off-topic hits in; relevance sort is already RRF-ranked.
            min_topic_match=0.6 if sort_by in ("citations", "newest") else 0.0,
        )
        if include_citations:
            add_citations(final_rows)
        output = [shape_output(r, compact=compact, include_citations=include_citations) for r in final_rows]

        pushed = 0
        if output:
            res = await Actor.push_data(output, charged_event_name="research-paper")
            pushed = len(output)
            if res is not None and getattr(res, "event_charge_limit_reached", False):
                pushed = int(getattr(res, "charged_count", pushed) or pushed)
                Actor.log.warning("Maximum cost per run reached; output was truncated to the charged items.")

        elapsed_ms = int((time.monotonic() - t_start) * 1000)
        summary = {
            "query": query,
            "doi": doi,
            "sortBy": sort_by,
            "sourcesQueried": sources,
            "sourceStats": source_stats,
            "rawFetchedCount": len(raw_records),
            "deduplicatedCount": len(merged),
            "openalexEnrichment": enrich_stats,
            "recordsPushed": pushed,
            "timeBudgetSec": budget,
            "elapsedMs": elapsed_ms,
        }
        await Actor.set_value("SUMMARY", summary)
        if not output:
            await Actor.set_status_message("No papers matched. Try broader keywords, fewer filters, or a larger time budget.")
        else:
            await Actor.set_status_message(f"{pushed} papers from {sum(1 for s in source_stats.values() if s.get('fetched'))} sources in {elapsed_ms / 1000:.1f}s")
        Actor.log.info(
            f"Academic search complete: raw={len(raw_records)} dedup={len(merged)} pushed={pushed} in {elapsed_ms} ms"
        )
