"""Pure parsers, normalizers, deduplication, and async fetchers for Academic Research MCP Pro."""
from __future__ import annotations

import asyncio
import html
import math
import re
import time
import xml.etree.ElementTree as ET
from typing import Any
from urllib.parse import quote

import httpx

ATOM_NS = {"atom": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}
VALID_SOURCES = ("openalex", "arxiv", "pubmed", "crossref", "europepmc")
MAX_AUTHORS = 25
RRF_K = 60

OPENALEX_SELECT = (
    "id,doi,display_name,publication_year,publication_date,authorships,primary_location,"
    "best_oa_location,open_access,cited_by_count,abstract_inverted_index,topics,ids,type,biblio"
)
CROSSREF_SELECT = (
    "DOI,title,author,container-title,published-print,published-online,issued,created,"
    "is-referenced-by-count,link,URL,abstract,subject,publisher,type,volume,issue,page,license"
)


class Deadline:
    """Monotonic time budget shared by all fetchers of one run."""

    def __init__(self, seconds: float) -> None:
        self.end = time.monotonic() + max(0.5, float(seconds))

    def remaining(self) -> float:
        return max(0.0, self.end - time.monotonic())

    def expired(self) -> bool:
        return self.remaining() <= 0.05


class QuotaExhausted(Exception):
    """Raised when an upstream API signals that the daily/IP budget is used up (do not retry)."""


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
    authorships = item.get("authorships") or []
    authors = [
        ((a.get("author") or {}).get("display_name") or "").strip()
        for a in authorships[:MAX_AUTHORS]
        if (a.get("author") or {}).get("display_name")
    ]
    biblio = item.get("biblio") or {}
    first_page, last_page = biblio.get("first_page"), biblio.get("last_page")
    pages = f"{first_page}-{last_page}" if first_page and last_page and first_page != last_page else (first_page or None)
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
    oa_status = oa.get("oa_status")
    return {
        "title": strip_html(item.get("display_name") or item.get("title") or "") or "",
        "doi": doi,
        "arxivId": _arxiv_id_from_doi(doi),
        "pmid": clean_pmid((item.get("ids") or {}).get("pmid")),
        "openalexId": (str(item.get("id") or "").rsplit("/", 1)[-1] or None),
        "type": item.get("type"),
        "sourceType": src.get("type"),
        "volume": biblio.get("volume"),
        "issue": biblio.get("issue"),
        "pages": pages,
        "authorCount": len(authorships) or None,
        "oaStatus": oa_status,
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


def _arxiv_id_from_doi(doi: str | None) -> str | None:
    if not doi:
        return None
    m = re.match(r"^10\.48550/arxiv\.(.+)$", doi, flags=re.IGNORECASE)
    return m.group(1) if m else None


def arxiv_doi(arxiv_id: str | None) -> str | None:
    """arXiv registers DOIs 10.48550/arXiv.<id> for every paper (version suffix stripped)."""
    if not arxiv_id:
        return None
    base = re.sub(r"v\d+$", "", str(arxiv_id).strip())
    return f"10.48550/arxiv.{base.lower()}" if base else None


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
            for a in entry.findall("atom:author", ATOM_NS)[:MAX_AUTHORS]
            if (a.findtext("atom:name", default="", namespaces=ATOM_NS) or "").strip()
        ]
        author_count = len(entry.findall("atom:author", ATOM_NS))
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
                "type": "preprint",
                "authorCount": author_count or None,
                "citations": None,
                "isOpenAccess": True,
                "oaStatus": "green",
                "pdfUrl": pdf_url,
                "url": entry_id or (f"https://arxiv.org/abs/{arxiv_id}" if arxiv_id else None),
                "abstract": abstract,
                "topics": categories,
                "sources": ["arxiv"],
            }
        )
    return records


_MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
_SEASONS = {"spring": 3, "summer": 6, "fall": 9, "autumn": 9, "winter": 12}


def normalize_pubmed_date(raw: str | None) -> str | None:
    """'2025 Mar 10' -> '2025-03-10', '2025 Mar-Apr' -> '2025-03', '2024 Winter' -> '2024-12', '2025' -> '2025'."""
    if not raw:
        return None
    m = re.match(r"^\s*(\d{4})(?:[ /-]+([A-Za-z]{3,})[A-Za-z]*(?:-[A-Za-z]+)?(?:[ /-]+(\d{1,2}))?)?", str(raw))
    if not m:
        return str(raw).strip() or None
    year, mon, day = m.group(1), m.group(2), m.group(3)
    if not mon:
        return year
    month = _MONTHS.get(mon[:3].lower()) or _SEASONS.get(mon.lower())
    if not month:
        return year
    return f"{year}-{month:02d}-{int(day):02d}" if day else f"{year}-{month:02d}"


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
        all_authors = [a for a in (row.get("authors") or []) if a.get("name") and a.get("authtype", "Author") == "Author"]
        authors = [(a.get("name") or "").strip() for a in all_authors[:MAX_AUTHORS]]
        pdf_url = f"https://pmc.ncbi.nlm.nih.gov/articles/{pmc}/pdf/" if pmc else None
        records.append(
            {
                "title": strip_html(row.get("title") or "") or "",
                "doi": doi,
                "arxivId": None,
                "pmid": str(uid),
                "year": year,
                "publishedDate": normalize_pubmed_date(pub_date),
                "authors": authors,
                "venue": row.get("fulljournalname") or row.get("source"),
                "type": "journal-article",
                "volume": row.get("volume") or None,
                "issue": row.get("issue") or None,
                "pages": row.get("pages") or None,
                "authorCount": len(all_authors) or None,
                "citations": None,
                "isOpenAccess": bool(pmc),
                "oaStatus": "green" if pmc else None,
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
    authors: list[str] = []
    author_parts: list[list[str]] = []
    raw_authors = item.get("author") or []
    for a in raw_authors[:MAX_AUTHORS]:
        given = (a.get("given") or "").strip()
        family = (a.get("family") or a.get("name") or "").strip()
        if family:
            authors.append(f"{given} {family}".strip())
            author_parts.append([family, given])
    venue_list = item.get("container-title") or []
    venue = venue_list[0] if venue_list else item.get("publisher")
    licenses = [str(lic.get("URL") or "").lower() for lic in (item.get("license") or [])]
    open_license = any("creativecommons.org" in u or "/cc-by" in u or "open-access" in u for u in licenses)
    pdf_url = None
    if open_license:
        for link in item.get("link") or []:
            if "pdf" in (link.get("content-type") or "").lower() and link.get("intended-application") != "text-mining":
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
        "type": item.get("type"),
        "volume": item.get("volume"),
        "issue": item.get("issue"),
        "pages": item.get("page"),
        "authorCount": len(raw_authors) or None,
        "_authorParts": author_parts or None,
        "citations": item.get("is-referenced-by-count"),
        "isOpenAccess": bool(open_license),
        "oaStatus": "open-license" if open_license else None,
        "pdfUrl": pdf_url,
        "url": item.get("URL") or (f"https://doi.org/{doi}" if doi else None),
        "abstract": strip_html(re.sub(r"^\s*(<jats:title>\s*Abstract\s*</jats:title>)", "", item.get("abstract") or "")),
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
    all_authors = [a.strip().rstrip(".") for a in authors_str.split(",") if a.strip()]
    authors = all_authors[:MAX_AUTHORS]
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
        "type": "journal-article" if item.get("journalTitle") else None,
        "volume": item.get("journalVolume") or None,
        "issue": item.get("issue") or None,
        "pages": item.get("pageInfo") or None,
        "authorCount": len(all_authors) or None,
        "citations": item.get("citedByCount"),
        "isOpenAccess": is_oa,
        "oaStatus": "green" if pmcid else None,
        "pdfUrl": pdf_url,
        "url": url,
        "abstract": strip_html(item.get("abstractText")),
        "topics": [],
        "sources": ["europepmc"],
    }


_SOURCE_WEIGHTS = {"openalex": 1.0, "arxiv": 1.0, "pubmed": 1.0, "europepmc": 0.9, "crossref": 0.75}
_FILL_FIELDS = (
    "arxivId", "pmid", "openalexId", "year", "publishedDate", "type", "sourceType",
    "volume", "issue", "pages", "pdfUrl", "url", "oaStatus",
)


def _is_preprint_venue(venue: Any) -> bool:
    v = str(venue or "").strip().lower()
    return not v or v.startswith("arxiv") or "ssrn" in v or "biorxiv" in v or "medrxiv" in v


def _rrf_contribution(rec: dict[str, Any]) -> float:
    rank = rec.get("_rank")
    if not isinstance(rank, int) or rank < 0:
        return 0.0
    src = (rec.get("sources") or [""])[0]
    return _SOURCE_WEIGHTS.get(src, 0.8) / (RRF_K + rank)


def _absorb(dst: dict[str, Any], rec: dict[str, Any]) -> None:
    """Merge one duplicate record into dst, keeping the richest value of every field."""
    for s in rec.get("sources") or []:
        if s not in dst["sources"]:
            dst["sources"].append(s)
    new_authors = rec.get("authors") or []
    if len(new_authors) > len(dst.get("authors") or []):
        dst["authors"] = list(new_authors)
        dst["_authorParts"] = rec.get("_authorParts")
    elif rec.get("_authorParts") and not dst.get("_authorParts") and len(new_authors) == len(dst.get("authors") or []):
        dst["authors"] = list(new_authors)
        dst["_authorParts"] = rec["_authorParts"]
    if (rec.get("authorCount") or 0) > (dst.get("authorCount") or 0):
        dst["authorCount"] = rec["authorCount"]
    for f in _FILL_FIELDS:
        if not dst.get(f) and rec.get(f):
            dst[f] = rec[f]
    # Prefer the published venue/type over a preprint server once we know it.
    if rec.get("venue") and (not dst.get("venue") or (_is_preprint_venue(dst.get("venue")) and not _is_preprint_venue(rec.get("venue")))):
        dst["venue"] = rec["venue"]
        if rec.get("type"):
            dst["type"] = rec["type"]
        if rec.get("sourceType"):
            dst["sourceType"] = rec["sourceType"]
    c_old, c_new = dst.get("citations"), rec.get("citations")
    if isinstance(c_new, int) and (c_old is None or c_new > c_old):
        dst["citations"] = c_new
    if rec.get("isOpenAccess"):
        dst["isOpenAccess"] = True
    if len(rec.get("abstract") or "") > len(dst.get("abstract") or ""):
        dst["abstract"] = rec["abstract"]
    for t in rec.get("topics") or []:
        if t not in dst["topics"] and len(dst["topics"]) < 8:
            dst["topics"].append(t)


def merge_and_deduplicate(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Merge duplicates by DOI then normalized title; accumulate weighted Reciprocal Rank Fusion in `_rrf`."""
    by_key: dict[str, dict[str, Any]] = {}
    title_to_key: dict[str, str] = {}
    order: list[str] = []

    for rec in records:
        if not rec.get("title"):
            continue
        doi = clean_doi(rec.get("doi"))
        tkey = normalize_title_key(rec.get("title"))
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
            merged["_rrf"] = _rrf_contribution(rec)
            merged.pop("_rank", None)
            by_key[key] = merged
            order.append(key)
            if tkey:
                title_to_key[tkey] = key
            if doi:
                by_key[f"doi:{doi}"] = merged
        else:
            dst = by_key[key]
            dst["_rrf"] = dst.get("_rrf", 0.0) + _rrf_contribution(rec)
            if not dst.get("doi") and doi:
                dst["doi"] = doi
                by_key[f"doi:{doi}"] = dst
            _absorb(dst, rec)

    seen_ids: set[int] = set()
    out: list[dict[str, Any]] = []
    for k in order:
        obj = by_key[k]
        if id(obj) not in seen_ids:
            seen_ids.add(id(obj))
            out.append(obj)
    return out


_QUERY_STOPWORDS = {
    "a", "an", "the", "of", "in", "on", "for", "to", "and", "or", "with", "by", "from", "at", "as", "is", "are",
    "via", "using", "based", "towards", "toward", "into", "vs", "versus", "not",
}


def _stem_tokens(text: str) -> set[str]:
    return {t[:5] for t in re.findall(r"[a-z0-9]+", (text or "").lower()) if len(t) >= 2 and t not in _QUERY_STOPWORDS}


def topic_match_ratio(rec: dict[str, Any], query: str) -> float:
    """Share of query terms (5-char prefix stems) present in the record's title + abstract + topics."""
    q = _stem_tokens(query)
    if not q:
        return 1.0
    hay = _stem_tokens(" ".join([rec.get("title") or "", rec.get("abstract") or "", " ".join(rec.get("topics") or [])]))
    return len(q & hay) / len(q)


def filter_and_sort(
    records: list[dict[str, Any]],
    *,
    year_from: int | None = None,
    year_to: int | None = None,
    open_access_only: bool = False,
    min_citations: int = 0,
    sort_by: str = "relevance",
    max_results: int = 20,
    query: str = "",
    min_topic_match: float = 0.0,
) -> list[dict[str, Any]]:
    filtered: list[dict[str, Any]] = []
    for r in records:
        if min_topic_match > 0 and query and topic_match_ratio(r, query) < min_topic_match:
            continue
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

    # Relevance = cross-source Reciprocal Rank Fusion with a mild citation-impact prior (x1.0 at 0 citations,
    # ~x1.2 at 100, ~x1.4 at 10k), normalized to 0..1 within the result set.
    for r in filtered:
        cites = r.get("citations") if isinstance(r.get("citations"), int) else 0
        r["_score"] = (r.get("_rrf") or 0.0) * (1.0 + 0.1 * math.log10(1 + max(0, cites)))
    max_score = max((r["_score"] for r in filtered), default=0.0)
    max_rrf = max_score
    for r in filtered:
        r["relevanceScore"] = round(r["_score"] / max_score, 4) if max_score > 0 else None

    if sort_by == "citations":
        filtered.sort(key=lambda r: (r.get("citations") if r.get("citations") is not None else -1, r.get("year") or 0), reverse=True)
    elif sort_by == "newest":
        filtered.sort(key=lambda r: (r.get("publishedDate") or str(r.get("year") or "0000")), reverse=True)
    elif max_rrf > 0:
        filtered.sort(key=lambda r: r.get("_score") or 0.0, reverse=True)
    return filtered[:max_results]


def apply_openalex_enrichment(rec: dict[str, Any], work: dict[str, Any]) -> None:
    """Fill citation counts, OA status/PDF, abstract and bibliographic fields from an OpenAlex work."""
    c_old, c_new = rec.get("citations"), work.get("citations")
    if isinstance(c_new, int) and (c_old is None or c_new > c_old):
        rec["citations"] = c_new
    if work.get("pdfUrl") and not rec.get("pdfUrl"):
        rec["pdfUrl"] = work["pdfUrl"]
    if work.get("isOpenAccess"):
        rec["isOpenAccess"] = True
    if work.get("oaStatus") and rec.get("oaStatus") in (None, "open-license"):
        rec["oaStatus"] = work["oaStatus"]
    if len(work.get("abstract") or "") > len(rec.get("abstract") or ""):
        rec["abstract"] = work["abstract"]
    if work.get("venue") and (not rec.get("venue") or (_is_preprint_venue(rec.get("venue")) and not _is_preprint_venue(work.get("venue")))):
        rec["venue"] = work["venue"]
        rec["sourceType"] = work.get("sourceType") or rec.get("sourceType")
        if work.get("type"):
            rec["type"] = work["type"]
    for f in ("openalexId", "type", "volume", "issue", "pages", "year", "publishedDate", "pmid"):
        if not rec.get(f) and work.get(f):
            rec[f] = work[f]
    if (work.get("authorCount") or 0) > (rec.get("authorCount") or 0):
        rec["authorCount"] = work["authorCount"]
    if not rec.get("authors") and work.get("authors"):
        rec["authors"] = list(work["authors"])
    if not rec.get("topics") and work.get("topics"):
        rec["topics"] = list(work["topics"])


async def _get_with_retries(
    client: httpx.AsyncClient,
    url: str,
    *,
    params: dict[str, Any] | None = None,
    retries: int = 2,
    deadline: Deadline | None = None,
    quota_statuses: tuple[int, ...] = (),
) -> httpx.Response | None:
    """GET with bounded retries that never sleeps past the run's deadline.

    Status codes in `quota_statuses` raise QuotaExhausted immediately (no retry), e.g. OpenAlex 429 when the
    shared per-IP daily budget is used up.
    """
    for attempt in range(retries + 1):
        if deadline is not None and deadline.expired():
            return None
        kwargs: dict[str, Any] = {"params": params}
        try:
            if deadline is not None:
                rem = deadline.remaining()
                kwargs["timeout"] = httpx.Timeout(max(0.5, min(rem, 12.0)), connect=max(0.5, min(rem, 6.0)))
                # httpx timeouts are per I/O operation; wait_for caps the total even for slow-trickling servers.
                resp = await asyncio.wait_for(client.get(url, **kwargs), timeout=max(0.3, rem))
            else:
                resp = await client.get(url, **kwargs)
        except (httpx.TimeoutException, httpx.TransportError, asyncio.TimeoutError):
            if attempt < retries and (deadline is None or deadline.remaining() > 1.5):
                await asyncio.sleep(0.5 * (attempt + 1))
                continue
            return None
        if resp.status_code == 200:
            return resp
        if resp.status_code in quota_statuses:
            raise QuotaExhausted(f"http_{resp.status_code}")
        if resp.status_code in (429, 500, 502, 503, 504) and attempt < retries:
            wait = 0.7 * (attempt + 1)
            ra = resp.headers.get("retry-after", "")
            if ra.strip().isdigit():
                wait = float(ra.strip())
            if wait > 3.0 or (deadline is not None and deadline.remaining() < wait + 1.0):
                return resp
            await asyncio.sleep(wait)
            continue
        return resp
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
    deadline: Deadline | None = None,
) -> tuple[list[dict[str, Any]], str | None]:
    params: dict[str, Any] = {"select": OPENALEX_SELECT}
    if api_key:
        params["api_key"] = api_key
    elif email:
        params["mailto"] = email
    # Without a key, 429 means the shared per-IP daily budget is gone: fail over instantly instead of retrying.
    quota = (429,) if not api_key else ()

    try:
        if doi:
            # Single-record lookups are free (0 credits) even without an API key.
            url = f"https://api.openalex.org/works/doi:{quote(doi, safe='/')}"
            resp = await _get_with_retries(client, url, params=params, deadline=deadline, quota_statuses=quota)
            if resp is None:
                return [], "network_error"
            if resp.status_code != 200:
                return [], f"http_{resp.status_code}"
            return [parse_openalex_work(resp.json())], None

        params["per-page"] = min(max(per_source, 1), 100)
        filters = []
        if sort_by in ("citations", "newest"):
            # Full-text `search` + a citation/date sort surfaces tangential mega-cited papers; restricting the
            # match to title+abstract keeps the sorted list on-topic.
            filters.append("title_and_abstract.search:" + re.sub(r"[,|:]+", " ", query).strip())
        else:
            params["search"] = query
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

        resp = await _get_with_retries(
            client, "https://api.openalex.org/works", params=params, deadline=deadline, quota_statuses=quota
        )
    except QuotaExhausted:
        return [], "quota_exhausted"
    if resp is None:
        return [], "network_error"
    if resp.status_code in (401, 403):
        return [], f"http_{resp.status_code}_check_api_key"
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
    deadline: Deadline | None = None,
) -> tuple[list[dict[str, Any]], str | None]:
    params = {
        "search_query": build_arxiv_query(query),
        "start": 0,
        "max_results": min(max(per_source, 1), 100),
        "sortBy": "submittedDate" if sort_by == "newest" else "relevance",
        "sortOrder": "descending",
    }
    resp = await _get_with_retries(client, "https://export.arxiv.org/api/query", params=params, deadline=deadline)
    if resp is None:
        return [], "network_error"
    if resp.status_code != 200:
        return [], f"http_{resp.status_code}"
    try:
        return parse_arxiv_feed(resp.text), None
    except ET.ParseError:
        return [], "invalid_xml"


async def fetch_pubmed(
    client: httpx.AsyncClient,
    *,
    query: str,
    per_source: int,
    year_from: int | None,
    year_to: int | None,
    sort_by: str,
    deadline: Deadline | None = None,
    email: str = "",
) -> tuple[list[dict[str, Any]], str | None]:
    term = query
    if year_from or year_to:
        lo = year_from or 1800
        hi = year_to or 2100
        term = f"({query}) AND ({lo}:{hi}[dp])"
    common = {"tool": "apify-academic-research-mcp", **({"email": email} if email else {})}
    search_params = {
        "db": "pubmed",
        "term": term,
        "retmode": "json",
        "retmax": min(max(per_source, 1), 100),
        "sort": "pub_date" if sort_by == "newest" else "relevance",
        **common,
    }
    r1 = await _get_with_retries(
        client, "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi", params=search_params, deadline=deadline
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
        params={"db": "pubmed", "id": ",".join(ids), "retmode": "json", **common},
        deadline=deadline,
    )
    if r2 is None:
        return [], "network_error"
    if r2.status_code != 200:
        return [], f"http_{r2.status_code}"
    rows = parse_pubmed_summaries(r2.json())
    order = {pid: i for i, pid in enumerate(ids)}
    rows.sort(key=lambda r: order.get(str(r.get("pmid")), 10**6))
    return rows, None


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
    deadline: Deadline | None = None,
) -> tuple[list[dict[str, Any]], str | None]:
    params: dict[str, Any] = {"mailto": email or "apify-academic-mcp@example.org"}
    if doi:
        resp = await _get_with_retries(
            client, f"https://api.crossref.org/works/{quote(doi, safe='/')}", params=params, deadline=deadline
        )
        if resp is None:
            return [], "network_error"
        if resp.status_code != 200:
            return [], f"http_{resp.status_code}"
        msg = resp.json().get("message")
        return ([parse_crossref_work(msg)] if isinstance(msg, dict) else []), None

    params["query"] = query
    params["rows"] = min(max(per_source, 1), 100)
    params["select"] = CROSSREF_SELECT
    filters = []
    if year_from is not None:
        filters.append(f"from-pub-date:{year_from}")
    if year_to is not None:
        filters.append(f"until-pub-date:{year_to}")
    if filters:
        params["filter"] = ",".join(filters)
    # Crossref's `query` is a loose bag-of-words match: sorting it by citations surfaces off-topic classics, so
    # we always take its relevance-ranked pool and sort locally (newest keeps a server-side date sort).
    if sort_by == "newest":
        params["sort"] = "published"
        params["order"] = "desc"

    resp = await _get_with_retries(client, "https://api.crossref.org/works", params=params, deadline=deadline)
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
    deadline: Deadline | None = None,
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
        client, "https://www.ebi.ac.uk/europepmc/webservices/rest/search", params=params, deadline=deadline, retries=0
    )
    if resp is None:
        return [], "timeout_or_network_error"
    if resp.status_code != 200:
        return [], f"http_{resp.status_code}"
    items = (resp.json().get("resultList") or {}).get("result") or []
    return [parse_europepmc_work(it) for it in items if isinstance(it, dict)], None


async def enrich_with_openalex(
    client: httpx.AsyncClient,
    records: list[dict[str, Any]],
    *,
    deadline: Deadline,
    api_key: str = "",
    concurrency: int = 10,
) -> dict[str, int]:
    """Free per-record OpenAlex lookups (0 credits) that add citations, OA PDFs and abstracts to non-OpenAlex hits."""
    targets: list[tuple[dict[str, Any], str]] = []
    for rec in records:
        if "openalex" in (rec.get("sources") or []) and rec.get("citations") is not None and rec.get("openalexId"):
            continue
        doi = clean_doi(rec.get("doi")) or arxiv_doi(rec.get("arxivId"))
        if doi:
            targets.append((rec, f"https://api.openalex.org/works/doi:{quote(doi, safe='/')}"))
        elif rec.get("pmid"):
            targets.append((rec, f"https://api.openalex.org/works/pmid:{rec['pmid']}"))
    stats = {"candidates": len(targets), "enriched": 0}
    if not targets or deadline.expired():
        return stats
    params: dict[str, Any] = {"select": OPENALEX_SELECT}
    if api_key:
        params["api_key"] = api_key
    sem = asyncio.Semaphore(max(1, concurrency))

    async def one(rec: dict[str, Any], url: str) -> None:
        async with sem:
            if deadline.expired():
                return
            try:
                resp = await _get_with_retries(client, url, params=params, retries=0, deadline=deadline)
            except QuotaExhausted:
                return
            if resp is None or resp.status_code != 200:
                return
            try:
                work = parse_openalex_work(resp.json())
            except ValueError:
                return
            apply_openalex_enrichment(rec, work)
            stats["enriched"] += 1

    await asyncio.gather(*(one(r, u) for r, u in targets), return_exceptions=True)
    return stats
