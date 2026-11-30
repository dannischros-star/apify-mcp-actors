"""Apify Actor: Academic Research Paper Search & Citations API (MCP Ready)."""
from __future__ import annotations

import asyncio
from typing import Any

import httpx
from apify import Actor

from .providers import (
    VALID_SOURCES,
    clean_doi,
    fetch_arxiv,
    fetch_crossref,
    fetch_europepmc,
    fetch_openalex,
    fetch_pubmed,
    filter_and_sort,
    merge_and_deduplicate,
)


async def main() -> None:
    async with Actor:
        inp: dict[str, Any] = await Actor.get_input() or {}
        query = str(inp.get("query") or "").strip()
        doi = clean_doi(inp.get("doi"))
        if not query and not doi:
            query = "large language model agents"

        raw_sources = inp.get("sources") or ["openalex", "arxiv", "pubmed", "crossref"]
        sources = [
            str(s).strip().lower()
            for s in raw_sources
            if str(s).strip().lower() in VALID_SOURCES
        ]
        if not sources:
            sources = ["openalex", "arxiv", "pubmed", "crossref"]
        if doi:
            sources = [s for s in sources if s in ("openalex", "crossref")] or ["openalex", "crossref"]

        max_results = max(1, min(int(inp.get("maxResults") or 20), 200))
        year_from = int(inp["yearFrom"]) if inp.get("yearFrom") is not None else None
        year_to = int(inp["yearTo"]) if inp.get("yearTo") is not None else None
        open_access_only = bool(inp.get("openAccessOnly", False))
        min_citations = max(0, int(inp.get("minCitations") or 0))
        sort_by = str(inp.get("sortBy") or "relevance").strip().lower()
        api_key = str(inp.get("openalexApiKey") or "").strip()
        email = str(inp.get("contactEmail") or "").strip() or "apify-academic-mcp@example.org"

        per_source = max(10, min(max_results, 60))
        headers = {
            "User-Agent": f"AcademicResearchMCPPro/1.0 (mailto:{email})",
            "Accept": "application/json, application/xml, text/xml;q=0.9",
        }
        Actor.log.info(
            f"Searching sources={sources} query={query!r} doi={doi!r} maxResults={max_results}"
        )

        source_stats: dict[str, Any] = {}
        raw_records: list[dict[str, Any]] = []

        async with httpx.AsyncClient(
            headers=headers,
            timeout=httpx.Timeout(25.0, connect=12.0),
            follow_redirects=True,
        ) as client:
            tasks: list[tuple[str, Any]] = []
            for src in sources:
                if src == "openalex":
                    tasks.append(
                        (
                            src,
                            fetch_openalex(
                                client,
                                query=query,
                                doi=doi,
                                per_source=per_source,
                                year_from=year_from,
                                year_to=year_to,
                                open_access_only=open_access_only,
                                sort_by=sort_by,
                                api_key=api_key,
                                email=email,
                            ),
                        )
                    )
                elif src == "arxiv":
                    tasks.append(
                        (src, fetch_arxiv(client, query=query, per_source=per_source, sort_by=sort_by))
                    )
                elif src == "pubmed":
                    tasks.append(
                        (
                            src,
                            fetch_pubmed(
                                client,
                                query=query,
                                per_source=per_source,
                                year_from=year_from,
                                year_to=year_to,
                                sort_by=sort_by,
                            ),
                        )
                    )
                elif src == "crossref":
                    tasks.append(
                        (
                            src,
                            fetch_crossref(
                                client,
                                query=query,
                                doi=doi,
                                per_source=per_source,
                                year_from=year_from,
                                year_to=year_to,
                                sort_by=sort_by,
                                email=email,
                            ),
                        )
                    )
                elif src == "europepmc":
                    tasks.append(
                        (
                            src,
                            fetch_europepmc(
                                client,
                                query=query,
                                per_source=per_source,
                                open_access_only=open_access_only,
                                sort_by=sort_by,
                            ),
                        )
                    )

            results = await asyncio.gather(
                *(asyncio.wait_for(coro, timeout=18.0) for _, coro in tasks),
                return_exceptions=True,
            )
            for (src, _), outcome in zip(tasks, results):
                if isinstance(outcome, Exception):
                    source_stats[src] = {"fetched": 0, "error": type(outcome).__name__}
                    Actor.log.warning(f"Source {src} raised {type(outcome).__name__}")
                else:
                    rows, err = outcome
                    source_stats[src] = {"fetched": len(rows), "error": err}
                    if err:
                        Actor.log.warning(f"Source {src} returned warning: {err}")
                    raw_records.extend(rows)

        merged = merge_and_deduplicate(raw_records)
        final_rows = filter_and_sort(
            merged,
            year_from=year_from,
            year_to=year_to,
            open_access_only=open_access_only,
            min_citations=min_citations,
            sort_by=sort_by,
            max_results=max_results,
        )

        if final_rows:
            await Actor.push_data(final_rows, charged_event_name="research-paper")

        summary = {
            "query": query,
            "doi": doi,
            "sourcesQueried": sources,
            "sourceStats": source_stats,
            "rawFetchedCount": len(raw_records),
            "deduplicatedCount": len(merged),
            "recordsPushed": len(final_rows),
        }
        await Actor.set_value("SUMMARY", summary)
        Actor.log.info(
            f"Academic search complete: raw={len(raw_records)} dedup={len(merged)} pushed={len(final_rows)}"
        )
