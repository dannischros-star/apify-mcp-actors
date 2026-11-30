"""Pure parsers, normalizers, deduplication, and async fetchers for Academic Research MCP Pro."""
from __future__ import annotations

import asyncio
import html
import re
import xml.etree.ElementTree as ET
from typing import Any
from urllib.parse import quote

import httpx

ATOM_NS = {"atom": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}
VALID_SOURCES = ("openalex", "arxiv", "pubmed", "crossref", "europepmc")


def clean_doi(raw: str | None) -> str | None:
    if not raw or not isinstance(raw, str):
        return None
    val = raw.strip()
    val = re.sub(r"^https?://(dx\.)?doi\.org/", "", val, flags=re.IGNORECASE)
    val = re.sub(r"^doi:\s*", "", val, flags=re.IGNORECASE).strip()
    return val.lower() or None


def normalize_title_key(title: str | None) -> str:
    if not title:
        return ""
    cleaned = re.sub(r"<[^>]+>", " ", html.unescape(title))
    cleaned = re.sub(r"[^a-z0-9]+", " ", cleaned.lower()).strip()
    return cleaned


def strip_html(text: str | None) -> str | None:
    if not text or not isinstance(text, str):
        return None
    cleaned = re.sub(r"<[^>]+>", " ", html.unescape(text))
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned or None


def reconstruct_openalex_abstract(inverted_index: dict[str, list[int]] | None) -> str | None:
    if not isinstance(inverted_index, dict) or not inverted_index:
        return None
    positions: list[tuple[int, str]] = []
    for word, idxs in inverted_index.items():
        if not isinstance(idxs, list):
            continue
        for pos in idxs:
            if isinstance(pos, int):
                positions.append((pos, word))
    if not positions:
        return None
    positions.sort(key=lambda pair: pair[0])
    return " ".join(word for _, word in positions).strip() or None


def parse_openalex_work(item: dict[str, Any]) -> dict[str, Any]:
    doi = clean_doi(item.get("doi"))
    oa = item.get("open_access") or {}
    best_oa = item.get("best_oa_location") or {}
    primary_loc = item.get("primary_location") or {}
    src = primary_loc.get("source") or {}
    authors = [
        ((a.get("author") or {}).get("display_name") or "").strip()
        for a in (item.get("authorships") or [])[:15]
        if (a.get("author") or {}).get("display_name")
    ]
    topics = [
        (c.get("display_name") or "").strip()
        for c in (item.get("concepts") or item.get("topics") or [])[:6]
        if c.get("display_name")
    ]
    pdf_url = best_oa.get("pdf_url") or primary_loc.get("pdf_url") or oa.get("oa_url")
    landing = primary_loc.get("landing_page_url") or (f"https://doi.org/{doi}" if doi else item.get("id"))
    pub_date = item.get("publication_date")
    year = item.get("publication_year")
    if year is None and isinstance(pub_date, str) and len(pub_date) >= 4 and pub_date[:4].isdigit():
        year = int(pub_date[:4])
    return {
        "title": strip_html(item.get("display_name") or item.get("title") or "") or "",
        "doi": doi,
        "arxivId": None,
        "pmid": clean_pmid((item.get("ids") or {}).get("pmid")),
        "year": year,
        "publishedDate": pub_date,
        "authors": authors,
        "venue": src.get("display_name"),
        "citations": item.get("cited_by_count"),
        "isOpenAccess": bool(oa.get("is_oa") or pdf_url),
        "pdfUrl": pdf_url,
        "url": landing,
        "abstract": reconstruct_openalex_abstract(item.get("abstract_inverted_index")),
        "topics": topics,
        "sources": ["openalex"],
    }


def clean_pmid(raw: str | None) -> str | None:
    if not raw or not isinstance(raw, str):
        return None
    m = re.search(r"(\d+)", raw)
    return m.group(1) if m else None


def parse_arxiv_feed(xml_text: str) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    if not xml_text or not xml_text.strip():
        return records
    root = ET.fromstring(xml_text)
    for entry in root.findall("atom:entry", ATOM_NS):
        entry_id = (entry.findtext("atom:id", default="", namespaces=ATOM_NS) or "").strip()
        arxiv_id = entry_id.rsplit("/abs/", 1)[-1].strip() if "/abs/" in entry_id else None
        title = strip_html(entry.findtext("atom:title", default="", namespaces=ATOM_NS)) or ""
        abstract = strip_html(entry.findtext("atom:summary", default="", namespaces=ATOM_NS))
        published = (entry.findtext("atom:published", default="", namespaces=ATOM_NS) or "").strip()
        pub_date = published[:10] if len(published) >= 10 else None
        year = int(pub_date[:4]) if pub_date and pub_date[:4].isdigit() else None
        authors = [
            (a.findtext("atom:name", default="", namespaces=ATOM_NS) or "").strip()
            for a in entry.findall("atom:author", ATOM_NS)[:15]
            if (a.findtext("atom:name", default="", namespaces=ATOM_NS) or "").strip()
        ]
        doi = clean_doi(entry.findtext("arxiv:doi", default="", namespaces=ATOM_NS))
        categories = [
            el.attrib.get("term", "").strip()
            for el in entry.findall("atom:category", ATOM_NS)[:6]
            if el.attrib.get("term")
        ]
        pdf_url = None
        for link in entry.findall("atom:link", ATOM_NS):
            if link.attrib.get("title") == "pdf" or link.attrib.get("type") == "application/pdf":
                pdf_url = link.attrib.get("href")
                break
        if not pdf_url and arxiv_id:
            pdf_url = f"https://arxiv.org/pdf/{arxiv_id}.pdf"
        records.append(
            {
                "title": title,
                "doi": doi,
                "arxivId": arxiv_id,
                "pmid": None,
                "year": year,
                "publishedDate": pub_date,
                "authors": authors,
                "venue": f"arXiv ({categories[0]})" if categories else "arXiv",
                "citations": None,
                "isOpenAccess": True,
                "pdfUrl": pdf_url,
                "url": entry_id or (f"https://arxiv.org/abs/{arxiv_id}" if arxiv_id else None),
                "abstract": abstract,
                "topics": categories,
                "sources": ["arxiv"],
            }
        )
    return records


def parse_pubmed_summaries(summary_json: dict[str, Any]) -> list[dict[str, Any]]:
    result = summary_json.get("result") or {}
    uids = result.get("uids") or []
    records: list[dict[str, Any]] = []
    for uid in uids:
        row = result.get(str(uid))
        if not isinstance(row, dict):
            continue
        doi = None
        pmc = None
        for aid in row.get("articleids") or []:
            idtype = aid.get("idtype")
            if idtype == "doi":
                doi = clean_doi(aid.get("value"))
            elif idtype == "pmc":
                pmc = (aid.get("value") or "").strip()
        pub_date = (row.get("pubdate") or row.get("epubdate") or "").strip()
        m_year = re.search(r"\b(19\d{2}|20\d{2})\b", pub_date)
        year = int(m_year.group(1)) if m_year else None
        authors = [
            (a.get("name") or "").strip()
            for a in (row.get("authors") or [])[:15]
            if a.get("name")
        ]
        pdf_url = f"https://pmc.ncbi.nlm.nih.gov/articles/{pmc}/pdf/" if pmc else None
        records.append(
            {
                "title": strip_html(row.get("title") or "") or "",
                "doi": doi,
                "arxivId": None,
                "pmid": str(uid),
                "year": year,
                "publishedDate": pub_date or None,
                "authors": authors,
                "venue": row.get("fulljournalname") or row.get("source"),
                "citations": None,
                "isOpenAccess": bool(pmc),
                "pdfUrl": pdf_url,
                "url": f"https://pubmed.ncbi.nlm.nih.gov/{uid}/",
                "abstract": None,
                "topics": [],
                "sources": ["pubmed"],
            }
        )
    return records


def parse_crossref_work(item: dict[str, Any]) -> dict[str, Any]:
    doi = clean_doi(item.get("DOI"))
    titles = item.get("title") or []
    title = strip_html(titles[0] if titles else "") or ""
    date_parts = (
        (item.get("published-print") or {}).get("date-parts")
        or (item.get("published-online") or {}).get("date-parts")
        or (item.get("issued") or {}).get("date-parts")
        or (item.get("created") or {}).get("date-parts")
        or []
    )
    year = None
    pub_date = None
    if date_parts and isinstance(date_parts[0], list) and date_parts[0]:
        parts = date_parts[0]
        if isinstance(parts[0], int):
            year = parts[0]
            pub_date = "-".join(f"{p:02d}" if idx > 0 else str(p) for idx, p in enumerate(parts[:3]))
    authors = []
    for a in (item.get("author") or [])[:15]:
        full = " ".join(p for p in ((a.get("given") or "").strip(), (a.get("family") or "").strip()) if p)
        if full:
            authors.append(full)
    venue_list = item.get("container-title") or []
    venue = venue_list[0] if venue_list else item.get("publisher")
    pdf_url = None
    for link in item.get("link") or []:
        if "pdf" in (link.get("content-type") or "").lower():
            pdf_url = link.get("URL")
            break
    return {
        "title": title,
        "doi": doi,
        "arxivId": None,
        "pmid": None,
        "year": year,
        "publishedDate": pub_date,
        "authors": authors,
        "venue": venue,
        "citations": item.get("is-referenced-by-count"),
        "isOpenAccess": bool(pdf_url),
        "pdfUrl": pdf_url,
        "url": item.get("URL") or (f"https://doi.org/{doi}" if doi else None),
        "abstract": strip_html(item.get("abstract")),
        "topics": [s for s in (item.get("subject") or [])[:6] if isinstance(s, str)],
        "sources": ["crossref"],
    }


def parse_europepmc_work(item: dict[str, Any]) -> dict[str, Any]:
    doi = clean_doi(item.get("doi"))
    pmid = clean_pmid(item.get("pmid"))
    pmcid = (item.get("pmcid") or "").strip() or None
    year_raw = item.get("pubYear")
    year = int(year_raw) if isinstance(year_raw, (int, str)) and str(year_raw).isdigit() else None
    authors_str = item.get("authorString") or ""
    authors = [a.strip().rstrip(".") for a in authors_str.split(",") if a.strip()][:15]
    is_oa = str(item.get("isOpenAccess") or "").upper() == "Y" or bool(pmcid)
    pdf_url = f"https://europepmc.org/backend/ptpmcrender.fcgi?accid={pmcid}&blobtype=pdf" if pmcid else None
    url = (
        f"https://europepmc.org/article/MED/{pmid}"
        if pmid
        else (f"https://doi.org/{doi}" if doi else None)
    )
    return {
        "title": strip_html(item.get("title") or "") or "",
        "doi": doi,
        "arxivId": None,
        "pmid": pmid,
        "year": year,
        "publishedDate": item.get("firstPublicationDate") or (str(year) if year else None),
        "authors": authors,
        "venue": item.get("journalTitle") or item.get("pubType"),
        "citations": item.get("citedByCount"),
        "isOpenAccess": is_oa,
        "pdfUrl": pdf_url,
        "url": url,
        "abstract": strip_html(item.get("abstractText")),
        "topics": [],
        "sources": ["europepmc"],
    }


def merge_and_deduplicate(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_key: dict[str, dict[str, Any]] = {}
    title_to_key: dict[str, str] = {}
    order: list[str] = []

    for rec in records:
        if not rec.get("title"):
            continue
        doi = clean_doi(rec.get("doi"))
        tkey = normalize_title_key(rec.get("title"))
        key = None
        if doi and f"doi:{doi}" in by_key:
            key = f"doi:{doi}"
        elif tkey and tkey in title_to_key:
            key = title_to_key[tkey]
        else:
            key = f"doi:{doi}" if doi else f"title:{tkey}"

        if key not in by_key:
            merged = dict(rec)
            merged["sources"] = list(dict.fromkeys(rec.get("sources") or []))
            merged["authors"] = list(rec.get("authors") or [])
            merged["topics"] = list(dict.fromkeys(rec.get("topics") or []))
            by_key[key] = merged
            order.append(key)
            if tkey:
                title_to_key[tkey] = key
            if doi:
                by_key[f"doi:{doi}"] = merged
        else:
            dst = by_key[key]
            for s in rec.get("sources") or []:
                if s not in dst["sources"]:
                    dst["sources"].append(s)
            if not dst.get("doi") and doi:
                dst["doi"] = doi
                by_key[f"doi:{doi}"] = dst
            if not dst.get("arxivId") and rec.get("arxivId"):
                dst["arxivId"] = rec["arxivId"]
            if not dst.get("pmid") and rec.get("pmid"):
                dst["pmid"] = rec["pmid"]
            if not dst.get("year") and rec.get("year"):
                dst["year"] = rec["year"]
            if not dst.get("publishedDate") and rec.get("publishedDate"):
                dst["publishedDate"] = rec["publishedDate"]
            if len(rec.get("authors") or []) > len(dst.get("authors") or []):
                dst["authors"] = list(rec["authors"])
            if not dst.get("venue") and rec.get("venue"):
                dst["venue"] = rec["venue"]
            c_old, c_new = dst.get("citations"), rec.get("citations")
            if isinstance(c_new, int) and (c_old is None or c_new > c_old):
                dst["citations"] = c_new
            if rec.get("isOpenAccess"):
                dst["isOpenAccess"] = True
            if not dst.get("pdfUrl") and rec.get("pdfUrl"):
                dst["pdfUrl"] = rec["pdfUrl"]
            if not dst.get("url") and rec.get("url"):
                dst["url"] = rec["url"]
            if len(rec.get("abstract") or "") > len(dst.get("abstract") or ""):
                dst["abstract"] = rec["abstract"]
            for t in rec.get("topics") or []:
                if t not in dst["topics"] and len(dst["topics"]) < 8:
                    dst["topics"].append(t)

    seen_ids: set[int] = set()
    out: list[dict[str, Any]] = []
    for k in order:
        obj = by_key[k]
        if id(obj) not in seen_ids:
            seen_ids.add(id(obj))
            out.append(obj)
    return out


def filter_and_sort(
    records: list[dict[str, Any]],
    *,
    year_from: int | None = None,
    year_to: int | None = None,
    open_access_only: bool = False,
    min_citations: int = 0,
    sort_by: str = "relevance",
    max_results: int = 20,
) -> list[dict[str, Any]]:
    filtered: list[dict[str, Any]] = []
    for r in records:
        yr = r.get("year")
        if year_from is not None and (yr is None or yr < year_from):
            continue
        if year_to is not None and (yr is None or yr > year_to):
            continue
        if open_access_only and not (r.get("isOpenAccess") or r.get("pdfUrl")):
            continue
        cites = r.get("citations")
        if min_citations > 0 and (cites is None or cites < min_citations):
            continue
        filtered.append(r)

    if sort_by == "citations":
        filtered.sort(key=lambda r: (r.get("citations") or -1, r.get("year") or 0), reverse=True)
    elif sort_by == "newest":
        filtered.sort(key=lambda r: (r.get("publishedDate") or str(r.get("year") or "0000")), reverse=True)
    return filtered[:max_results]


async def _get_with_retries(
    client: httpx.AsyncClient,
    url: str,
    *,
    params: dict[str, Any] | None = None,
    retries: int = 3,
) -> httpx.Response | None:
    for attempt in range(retries):
        try:
            resp = await client.get(url, params=params)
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


async def fetch_openalex(
    client: httpx.AsyncClient,
    *,
    query: str,
    doi: str | None,
    per_source: int,
    year_from: int | None,
    year_to: int | None,
    open_access_only: bool,
    sort_by: str,
    api_key: str,
    email: str,
) -> tuple[list[dict[str, Any]], str | None]:
    params: dict[str, Any] = {}
    if api_key:
        params["api_key"] = api_key
    if email:
        params["mailto"] = email

    if doi:
        url = f"https://api.openalex.org/works/https://doi.org/{quote(doi, safe='/')}"
        resp = await _get_with_retries(client, url, params=params)
        if resp is None:
            return [], "network_error"
        if resp.status_code != 200:
            return [], f"http_{resp.status_code}"
        return [parse_openalex_work(resp.json())], None

    params["search"] = query
    params["per-page"] = min(max(per_source, 1), 100)
    filters = []
    if year_from is not None:
        filters.append(f"from_publication_date:{year_from}-01-01")
    if year_to is not None:
        filters.append(f"to_publication_date:{year_to}-12-31")
    if open_access_only:
        filters.append("is_oa:true")
    if filters:
        params["filter"] = ",".join(filters)
    if sort_by == "citations":
        params["sort"] = "cited_by_count:desc"
    elif sort_by == "newest":
        params["sort"] = "publication_date:desc"

    resp = await _get_with_retries(client, "https://api.openalex.org/works", params=params)
    if resp is None:
        return [], "network_error"
    if resp.status_code != 200:
        return [], f"http_{resp.status_code}"
    items = resp.json().get("results") or []
    return [parse_openalex_work(it) for it in items if isinstance(it, dict)], None


def build_arxiv_query(query: str) -> str:
    tokens = [re.sub(r'[^a-zA-Z0-9._-]+', '', tok) for tok in query.strip().split()]
    tokens = [t for t in tokens if t]
    if not tokens:
        return "all:ai"
    if len(tokens) == 1:
        return f"all:{tokens[0]}"
    return " AND ".join(f"all:{t}" for t in tokens[:8])


async def fetch_arxiv(
    client: httpx.AsyncClient,
    *,
    query: str,
    per_source: int,
    sort_by: str,
) -> tuple[list[dict[str, Any]], str | None]:
    params = {
        "search_query": build_arxiv_query(query),
        "start": 0,
        "max_results": min(max(per_source, 1), 100),
        "sortBy": "submittedDate" if sort_by == "newest" else "relevance",
        "sortOrder": "descending",
    }
    resp = await _get_with_retries(client, "https://export.arxiv.org/api/query", params=params)
    if resp is None:
        return [], "network_error"
    if resp.status_code != 200:
        return [], f"http_{resp.status_code}"
    return parse_arxiv_feed(resp.text), None


async def fetch_pubmed(
    client: httpx.AsyncClient,
    *,
    query: str,
    per_source: int,
    year_from: int | None,
    year_to: int | None,
    sort_by: str,
) -> tuple[list[dict[str, Any]], str | None]:
    term = query
    if year_from or year_to:
        lo = year_from or 1800
        hi = year_to or 2100
        term = f"({query}) AND ({lo}:{hi}[dp])"
    search_params = {
        "db": "pubmed",
        "term": term,
        "retmode": "json",
        "retmax": min(max(per_source, 1), 100),
        "sort": "pub_date" if sort_by == "newest" else "relevance",
    }
    r1 = await _get_with_retries(
        client, "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi", params=search_params
    )
    if r1 is None:
        return [], "network_error"
    if r1.status_code != 200:
        return [], f"http_{r1.status_code}"
    ids = (r1.json().get("esearchresult") or {}).get("idlist") or []
    if not ids:
        return [], None
    r2 = await _get_with_retries(
        client,
        "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi",
        params={"db": "pubmed", "id": ",".join(ids), "retmode": "json"},
    )
    if r2 is None:
        return [], "network_error"
    if r2.status_code != 200:
        return [], f"http_{r2.status_code}"
    return parse_pubmed_summaries(r2.json()), None


async def fetch_crossref(
    client: httpx.AsyncClient,
    *,
    query: str,
    doi: str | None,
    per_source: int,
    year_from: int | None,
    year_to: int | None,
    sort_by: str,
    email: str,
) -> tuple[list[dict[str, Any]], str | None]:
    params: dict[str, Any] = {"mailto": email or "apify-academic-mcp@example.org"}
    if doi:
        resp = await _get_with_retries(
            client, f"https://api.crossref.org/works/{quote(doi, safe='/')}", params=params
        )
        if resp is None:
            return [], "network_error"
        if resp.status_code != 200:
            return [], f"http_{resp.status_code}"
        msg = resp.json().get("message")
        return ([parse_crossref_work(msg)] if isinstance(msg, dict) else []), None

    params["query"] = query
    params["rows"] = min(max(per_source, 1), 100)
    filters = []
    if year_from is not None:
        filters.append(f"from-pub-date:{year_from}")
    if year_to is not None:
        filters.append(f"until-pub-date:{year_to}")
    if filters:
        params["filter"] = ",".join(filters)
    if sort_by == "citations":
        params["sort"] = "is-referenced-by-count"
        params["order"] = "desc"
    elif sort_by == "newest":
        params["sort"] = "published"
        params["order"] = "desc"

    resp = await _get_with_retries(client, "https://api.crossref.org/works", params=params)
    if resp is None:
        return [], "network_error"
    if resp.status_code != 200:
        return [], f"http_{resp.status_code}"
    items = (resp.json().get("message") or {}).get("items") or []
    return [parse_crossref_work(it) for it in items if isinstance(it, dict)], None


async def fetch_europepmc(
    client: httpx.AsyncClient,
    *,
    query: str,
    per_source: int,
    open_access_only: bool,
    sort_by: str,
) -> tuple[list[dict[str, Any]], str | None]:
    q = f"({query}) AND OPEN_ACCESS:y" if open_access_only else query
    params: dict[str, Any] = {
        "query": q,
        "format": "json",
        "resultType": "lite",
        "pageSize": min(max(per_source, 1), 100),
    }
    if sort_by == "citations":
        params["sort"] = "CITED desc"
    elif sort_by == "newest":
        params["sort"] = "P_PDATE_D desc"

    resp = await _get_with_retries(
        client, "https://www.ebi.ac.uk/europepmc/webservices/rest/search", params=params
    )
    if resp is None:
        return [], "network_error"
    if resp.status_code != 200:
        return [], f"http_{resp.status_code}"
    items = (resp.json().get("resultList") or {}).get("result") or []
    return [parse_europepmc_work(it) for it in items if isinstance(it, dict)], None
