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
