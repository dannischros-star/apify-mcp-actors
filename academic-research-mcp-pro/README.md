# Academic Research Paper Search & Citations API (MCP Ready)

A fast, zero-CAPTCHA, 4-in-1 scholarly literature search, citation lookup, and open-access PDF aggregator built specifically for **AI agents (MCP)**, **n8n research pipelines**, and systematic reviews.

## Why Use Academic Research MCP Pro?

- **5 Authoritative Public Databases in 1 Call**: Queries **OpenAlex** (250M+ works), **arXiv**, **PubMed** (NCBI E-utilities), **Crossref**, and **Europe PMC** in parallel.
- **Automatic Cross-Source Deduplication**: Merges duplicate hits by normalized DOI and title, keeping the highest citation count, fullest abstract (reconstructed from OpenAlex inverted indexes), and direct Open-Access PDF link.
- **Ultra-Low Compute Footprint**: Runs at **256 MB RAM** with **Limited Permissions** and zero browser overhead — typically completes in 2–5 seconds.
- **Transparent Pay-Per-Event Pricing**: Charged strictly per deduplicated `research-paper` record (`$0.00499` / paper = `$4.99` per 1,000 papers).

## Example Input

```json
{
  "query": "large language model agents reasoning",
  "sources": ["openalex", "arxiv", "pubmed", "crossref"],
  "yearFrom": 2024,
  "openAccessOnly": false,
  "sortBy": "citations",
  "maxResults": 20
}
```

### Exact DOI Lookup Mode

```json
{
  "doi": "10.1038/s41586-021-03819-2",
  "sources": ["openalex", "crossref"]
}
```

## Example Output Item

```json
{
  "title": "ReAct: Synergizing Reasoning and Acting in Language Models",
  "doi": "10.48550/arxiv.2210.03629",
  "arxivId": "2210.03629",
  "pmid": null,
  "year": 2022,
  "publishedDate": "2022-10-06",
  "authors": ["Shunyu Yao", "Jeffrey Zhao", "Dian Yu"],
  "venue": "ICLR",
  "citations": 4812,
  "isOpenAccess": true,
  "pdfUrl": "https://arxiv.org/pdf/2210.03629.pdf",
  "url": "https://arxiv.org/abs/2210.03629",
  "abstract": "...",
  "topics": ["Large language models", "cs.CL"],
  "sources": ["openalex", "arxiv"]
}
```
