"""Unit tests for Academic Research MCP Pro."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.providers import (
    clean_doi,
    filter_and_sort,
    merge_and_deduplicate,
    parse_arxiv_feed,
    parse_crossref_work,
    parse_europepmc_work,
    parse_openalex_work,
    parse_pubmed_summaries,
    reconstruct_openalex_abstract,
)


def test_reconstruct_openalex_abstract_and_parse():
    inv = {"Large": [0], "language": [1], "models": [2], "reason.": [3]}
    assert reconstruct_openalex_abstract(inv) == "Large language models reason."
    raw = {
        "display_name": "Attention Is All You Need",
        "doi": "https://doi.org/10.48550/ARXIV.1706.03762",
        "publication_year": 2017,
        "publication_date": "2017-06-12",
        "cited_by_count": 120000,
        "open_access": {"is_oa": True, "oa_url": "https://arxiv.org/pdf/1706.03762.pdf"},
        "authorships": [{"author": {"display_name": "Ashish Vaswani"}}],
        "primary_location": {"source": {"display_name": "NeurIPS"}, "landing_page_url": "https://arxiv.org/abs/1706.03762"},
        "abstract_inverted_index": inv,
        "concepts": [{"display_name": "Transformer"}],
    }
    p = parse_openalex_work(raw)
    assert p["doi"] == "10.48550/arxiv.1706.03762"
    assert p["citations"] == 120000
    assert p["isOpenAccess"] is True
    assert p["abstract"] == "Large language models reason."
    assert p["venue"] == "NeurIPS"


def test_parse_arxiv_feed():
    xml = """<?xml version="1.0" encoding="UTF-8"?>
    <feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom">
      <entry>
        <id>http://arxiv.org/abs/2401.12345v1</id>
        <published>2024-01-22T18:00:00Z</published>
        <title>Agentic  Reasoning\nBenchmark</title>
        <summary>We propose a new benchmark.</summary>
        <author><name>Jane Doe</name></author>
        <arxiv:doi>10.1000/test.doi</arxiv:doi>
        <category term="cs.AI" />
        <link title="pdf" href="http://arxiv.org/pdf/2401.12345v1" type="application/pdf" />
      </entry>
    </feed>"""
    rows = parse_arxiv_feed(xml)
    assert len(rows) == 1
    assert rows[0]["arxivId"] == "2401.12345v1"
    assert rows[0]["doi"] == "10.1000/test.doi"
    assert rows[0]["year"] == 2024
    assert rows[0]["pdfUrl"] == "http://arxiv.org/pdf/2401.12345v1"


def test_parse_pubmed_crossref_europepmc_and_dedup():
    pm = parse_pubmed_summaries(
        {
            "result": {
                "uids": ["12345678"],
                "12345678": {
                    "title": "CRISPR Base Editing in Vivo.",
                    "pubdate": "2025 Mar 10",
                    "fulljournalname": "Nature Biotechnology",
                    "authors": [{"name": "Alice Smith"}],
                    "articleids": [{"idtype": "doi", "value": "10.1038/test1"}, {"idtype": "pmc", "value": "PMC999999"}],
                },
            }
        }
    )
    cr = parse_crossref_work(
        {
            "DOI": "10.1038/TEST1",
            "title": ["CRISPR Base Editing in Vivo"],
            "issued": {"date-parts": [[2025, 3, 10]]},
            "is-referenced-by-count": 42,
            "author": [{"given": "Alice", "family": "Smith"}, {"given": "Bob", "family": "Lee"}],
            "container-title": ["Nature Biotechnology"],
            "abstract": "<jats:p>Detailed abstract text.</jats:p>",
        }
    )
    ep = parse_europepmc_work(
        {
            "doi": "10.1038/test1",
            "pmid": "12345678",
            "pmcid": "PMC999999",
            "title": "CRISPR Base Editing in Vivo",
            "pubYear": "2025",
            "citedByCount": 55,
            "isOpenAccess": "Y",
            "journalTitle": "Nature Biotechnology",
            "authorString": "Smith A, Lee B.",
        }
    )
    merged = merge_and_deduplicate(pm + [cr, ep])
    assert len(merged) == 1
    row = merged[0]
    assert set(row["sources"]) == {"pubmed", "crossref", "europepmc"}
    assert row["citations"] == 55
    assert row["pmid"] == "12345678"
    assert row["abstract"] == "Detailed abstract text."
    assert row["isOpenAccess"] is True

    filtered = filter_and_sort(merged, year_from=2025, min_citations=50, open_access_only=True, sort_by="citations")
    assert len(filtered) == 1
    assert clean_doi("https://dx.doi.org/10.1038/TEST1") == "10.1038/test1"


# ---------------------------------------------------------------- v1.1: citations, ranking, budget, enrichment
import asyncio
import time

import httpx

from src.citations import add_citations, apa_author_list, format_bibtex, split_name
from src.providers import (
    Deadline,
    apply_openalex_enrichment,
    arxiv_doi,
    enrich_with_openalex,
    fetch_europepmc,
    fetch_openalex,
    normalize_pubmed_date,
    topic_match_ratio,
)


def test_split_name_variants():
    assert split_name("Shunyu Yao") == ("Yao", "Shunyu")
    assert split_name("Smith JA") == ("Smith", "J. A.")
    assert split_name("van der Berg M") == ("van der Berg", "M.")
    assert split_name("Ludwig van Beethoven") == ("van Beethoven", "Ludwig")
    assert split_name("García Márquez, Gabriel") == ("García Márquez", "Gabriel")
    assert split_name("Plato") == ("Plato", "")


def test_apa_and_bibtex_formatting():
    assert apa_author_list(["Ada Lovelace"]) == "Lovelace, A."
    assert apa_author_list(["Ada Lovelace", "Alan Turing"]) == "Lovelace, A., & Turing, A."
    assert apa_author_list(["Grace Hopper", "Edsger Dijkstra", "Barbara Liskov"]) == "Hopper, G., Dijkstra, E., & Liskov, B."
    recs = [
        {
            "title": "Highly accurate protein structure prediction with AlphaFold",
            "authors": ["John Jumper", "Richard Evans"],
            "_authorParts": [["Jumper", "John"], ["Evans", "Richard"]],
            "authorCount": 2,
            "year": 2021,
            "venue": "Nature",
            "volume": "596",
            "issue": "7873",
            "pages": "583-589",
            "doi": "10.1038/s41586-021-03819-2",
            "type": "journal-article",
        },
        {
            "title": "ReAct: Synergizing Reasoning and Acting in Language Models",
            "authors": ["Shunyu Yao"],
            "year": 2022,
            "venue": "arXiv (cs.CL)",
            "arxivId": "2210.03629v3",
        },
        {"title": "Same Key Paper", "authors": ["Shunyu Yao"], "year": 2022, "venue": "X"},
        {"title": "Same Key Paper 2", "authors": ["Shunyu Yao"], "year": 2022, "venue": "Y"},
    ]
    add_citations(recs)
    assert recs[0]["citationApa"] == (
        "Jumper, J., & Evans, R. (2021). Highly accurate protein structure prediction with AlphaFold. "
        "Nature, 596(7873), 583–589. https://doi.org/10.1038/s41586-021-03819-2"
    )
    assert recs[0]["bibtex"].startswith("@article{jumper2021highly,")
    assert "pages = {583--589}" in recs[0]["bibtex"]
    assert "journal = {arXiv preprint arXiv:2210.03629}" in recs[1]["bibtex"]
    assert "(arXiv:2210.03629). arXiv. https://doi.org/10.48550/arXiv.2210.03629" in recs[1]["citationApa"]
    assert recs[2]["citationKey"] == "yao2022same" and recs[3]["citationKey"] == "yao2022samea"
    esc = format_bibtex({"title": "A & B: 100% {x}", "authors": ["Smith JA"], "year": 2020, "venue": "J"})
    assert r"A \& B: 100\% \{x\}" in esc


def test_rrf_relevance_prefers_cross_source_agreement():
    a = {"title": "Only In OpenAlex", "sources": ["openalex"], "_rank": 0}
    b1 = {"title": "Found Twice", "sources": ["openalex"], "_rank": 3, "doi": "10.1/x"}
    b2 = {"title": "Found twice", "sources": ["arxiv"], "_rank": 2}
    merged = merge_and_deduplicate([a, b1, b2])
    ranked = filter_and_sort(merged, sort_by="relevance", max_results=5)
    assert ranked[0]["title"] == "Found Twice"
    assert ranked[0]["relevanceScore"] == 1.0
    assert set(ranked[0]["sources"]) == {"openalex", "arxiv"}


def test_topic_gate_and_dates_and_arxiv_doi():
    off = {"title": "A simple method for estimating evolutionary rates of base substitutions", "abstract": ""}
    on = {"title": "Programmable base editing of A to G in genomic DNA with CRISPR", "abstract": ""}
    assert topic_match_ratio(on, "CRISPR base editing") == 1.0
    assert topic_match_ratio(off, "CRISPR base editing") < 0.6
    kept = filter_and_sort([dict(off, citations=25000), dict(on, citations=4000)], sort_by="citations",
                           query="CRISPR base editing", min_topic_match=0.6)
    assert [k["title"] for k in kept] == [on["title"]]
    assert normalize_pubmed_date("2025 Mar 10") == "2025-03-10"
    assert normalize_pubmed_date("2024 Winter") == "2024-12"
    assert arxiv_doi("2210.03629v3") == "10.48550/arxiv.2210.03629"


def test_crossref_tdm_link_is_not_open_access():
    closed = parse_crossref_work({
        "DOI": "10.1016/j.x.2020.1",
        "title": ["Closed Paper"],
        "license": [{"URL": "https://www.elsevier.com/tdm/userlicense/1.0/"}],
        "link": [{"URL": "https://api.elsevier.com/content/article/PII:1?httpAccept=text/pdf",
                  "content-type": "application/pdf", "intended-application": "text-mining"}],
    })
    assert closed["isOpenAccess"] is False and closed["pdfUrl"] is None
    open_ = parse_crossref_work({
        "DOI": "10.1371/journal.pone.1",
        "title": ["Open Paper"],
        "license": [{"URL": "https://creativecommons.org/licenses/by/4.0/"}],
        "link": [{"URL": "https://journals.plos.org/x.pdf", "content-type": "application/pdf",
                  "intended-application": "similarity-checking"}],
    })
    assert open_["isOpenAccess"] is True and open_["pdfUrl"].endswith(".pdf")


def test_openalex_enrichment_fills_citations_and_pdf():
    rec = {"title": "ReAct", "sources": ["arxiv"], "arxivId": "2210.03629v3", "citations": None,
           "venue": "arXiv (cs.CL)", "pdfUrl": None, "isOpenAccess": True, "oaStatus": "green", "topics": []}
    work = parse_openalex_work({
        "id": "https://openalex.org/W4304195432", "doi": "https://doi.org/10.48550/arxiv.2210.03629",
        "display_name": "ReAct", "cited_by_count": 14840, "type": "preprint",
        "open_access": {"is_oa": True, "oa_status": "green"},
        "best_oa_location": {"pdf_url": "https://arxiv.org/pdf/2210.03629"},
        "primary_location": {"source": {"display_name": "International Conference on Learning Representations", "type": "conference"}},
    })
    apply_openalex_enrichment(rec, work)
    assert rec["citations"] == 14840
    assert rec["pdfUrl"] == "https://arxiv.org/pdf/2210.03629"
    assert rec["venue"].startswith("International Conference") and rec["openalexId"] == "W4304195432"


def _mock_client(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def test_openalex_quota_fails_over_without_retry():
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(429, json={"error": "budget"})

    async def run():
        async with _mock_client(handler) as c:
            return await fetch_openalex(c, query="x", doi=None, per_source=5, year_from=None, year_to=None,
                                        open_access_only=False, sort_by="relevance", api_key="", email="")

    rows, err = asyncio.run(run())
    assert rows == [] and err == "quota_exhausted" and calls["n"] == 1


def test_slow_source_respects_deadline():
    async def handler(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(5)
        return httpx.Response(200, json={"resultList": {"result": []}})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            t = time.monotonic()
            res = await fetch_europepmc(c, query="x", per_source=5, open_access_only=False, sort_by="relevance",
                                        deadline=Deadline(1.0))
            return res, time.monotonic() - t

    (rows, err), elapsed = asyncio.run(run())
    assert rows == [] and err is not None
    assert elapsed < 2.5


def test_enrichment_uses_free_single_lookups():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(200, json={"id": "https://openalex.org/W1", "display_name": "T", "cited_by_count": 7,
                                         "open_access": {"is_oa": False, "oa_status": "closed"}})

    recs = [{"title": "T", "sources": ["pubmed"], "pmid": "123", "citations": None, "topics": []},
            {"title": "U", "sources": ["arxiv"], "arxivId": "2401.00001v2", "citations": None, "topics": []}]

    async def run():
        async with _mock_client(handler) as c:
            return await enrich_with_openalex(c, recs, deadline=Deadline(5))

    stats = asyncio.run(run())
    assert stats["enriched"] == 2 and all(r["citations"] == 7 for r in recs)
    assert any("/works/pmid:123" in u for u in seen) and any("/works/doi:10.48550/arxiv.2401.00001" in u for u in seen)
