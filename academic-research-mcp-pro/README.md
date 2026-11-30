# Academic Paper Search API: Citations, BibTeX & Open-Access PDFs

Search **OpenAlex, arXiv, PubMed, Crossref and Europe PMC in one call** and get deduplicated papers with
**citation counts, open-access PDF links, abstracts and ready-to-paste APA 7 and BibTeX citations**. Built for AI
research agents, literature reviews, RAG pipelines and weekly paper digests.

**$4.99 per 1,000 papers** · free scholarly APIs · time-boxed (default 6 s budget, typically 2-4 s) · 256 MB · limited permissions

## Why this research API

- **5 databases, one ranked list**: results are merged by DOI and title and ranked with Reciprocal Rank Fusion, so papers found by several databases rise to the top.
- **Citations for everything**: arXiv, PubMed and Crossref hits are enriched with OpenAlex citation counts, open-access PDFs and abstracts (free single-record lookups, run in parallel).
- **Ready-to-use references**: `citationApa`, `bibtex` and a unique `citationKey` for every paper, generated instantly.
- **Agent-grade latency**: a hard time budget cancels slow sources (Europe PMC can take 30 s) and returns what is ready; the `SUMMARY` record shows each source's latency and status.
- **Honest open-access flags**: publisher text-mining links are not mistaken for free PDFs.

| | Typical academic search Actors on Apify Store | **This Actor** |
|---|---|---|
| Price per 1,000 papers | up to $62.50 | **$4.99** |
| Databases per call | 1-3 | **5** |
| APA and BibTeX | rarely | **every record** |
| Citation counts for arXiv/PubMed hits | no | **yes (OpenAlex enrichment)** |

## Quick start

```json
{ "query": "retrieval augmented generation", "sortBy": "citations", "yearFrom": 2020, "maxResults": 25 }
```

```json
{ "doi": "10.1038/s41586-021-03819-2" }
```

```json
{ "query": "GLP-1 receptor agonist cardiovascular outcomes", "sources": ["pubmed", "europepmc", "openalex"], "openAccessOnly": true, "timeBudgetSec": 15 }
```

## Output example (real data)

```json
{
  "title": "Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks",
  "authors": [
    "Patrick Lewis",
    "Ethan Perez",
    "Aleksandra Piktus",
    "Fabio Petroni",
    "Vladimir Karpukhin",
    "Naman Goyal",
    "…"
  ],
  "authorCount": 12,
  "year": 2020,
  "publishedDate": "2020-05-22",
  "venue": "neural information processing systems",
  "type": "conference-paper",
  "doi": "10.48550/arxiv.2005.11401",
  "arxivId": "2005.11401",
  "pmid": null,
  "openalexId": "W3098425262",
  "citations": 21381,
  "isOpenAccess": true,
  "oaStatus": "diamond",
  "pdfUrl": "https://proceedings.neurips.cc/paper_files/paper/2020/file/6b493230205f780e1bc26945df7481e5-Paper.pdf",
  "url": "https://proceedings.neurips.cc/paper_files/paper/2020/hash/6b493230205f780e1bc26945df7481e5-Abstract.html",
  "abstract": "Large pre-trained language models have been shown to store factual knowledge in their parameters, and achieve state-of-the-art results when fine-tuned on downstream NLP tasks. However, their ability to access and precisely manipulate knowle …",
  "topics": [
    "Topic Modeling",
    "Information Retrieval and Search Behavior",
    "Multimodal Machine Learning Applications"
  ],
  "sources": [
    "openalex"
  ],
  "relevanceScore": 1.0,
  "citationKey": "lewis2020retrieval",
  "citationApa": "Lewis, P., Perez, E., Piktus, A., Petroni, F., Karpukhin, V., Goyal, N., Küttler, H., Lewis, M., Yih, W.-T., Rocktäschel, T., Riedel, S., & Kiela, D. (2020). Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks. neural information processing systems, 33, 9459–9474. https://doi.org/10.48550/arxiv.2005.11401",
  "bibtex": "@inproceedings{lewis2020retrieval,\n  title = {{Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks}},\n  author = {Lewis, Patrick and Perez, Ethan and Piktus, Aleksandra and Petroni, Fabio and Karpukhin, Vladimir and Goyal, Naman and Küttler, Heinrich and Lewis, Mike and Yih, Wen-tau and Rocktäschel, Tim and Riedel, Sebastian and Kiela, Douwe},\n  booktitle = {neural information processing systems},\n  year = {2020},\n  volume = {33},\n  pages = {9459--9474},\n  doi = {10.48550/arxiv.2005.11401},\n  url = {https://proceedings.neurips.cc/paper_files/paper/2020/hash/6b493230205f780e1bc26945df7481e5-Abstract.html},\n  eprint = {2005.11401},\n  archivePrefix = {arXiv}\n}",
  "volume": "33",
  "issue": null,
  "pages": "9459-9474"
}
```

Use the dataset view **Citations (APA & BibTeX)** to export a reference list in one click.

## Use cases

- **AI research agents and RAG**: grounded, citable sources with abstracts and PDF links.
- **Literature reviews and systematic reviews**: one deduplicated list across five databases, exportable as BibTeX.
- **Weekly paper digests**: schedule a query and send new highly cited papers to Slack or email (n8n template included).
- **Competitive and technology intelligence**: track what is being published in your field.

## Use it from AI agents (MCP)

This Actor runs with **limited permissions**, so it is available to AI agents through the hosted Apify MCP server
and can even be paid for by agents over x402. Add it as a dedicated tool named `topaz_anemone--academic-research-mcp-pro`:

**Claude Desktop / Cursor / Windsurf / VS Code** (`mcp.json` or the app's MCP settings; sign in with OAuth on first use):

```json
{
  "mcpServers": {
    "academic-research-mcp-pro": {
      "url": "https://mcp.apify.com?tools=topaz_anemone/academic-research-mcp-pro"
    }
  }
}
```

**Claude Code**:

```bash
claude mcp add --transport http academic-research-mcp-pro "https://mcp.apify.com?tools=topaz_anemone/academic-research-mcp-pro"
```

Prefer an API token over OAuth? Add the header `"Authorization": "Bearer <APIFY_TOKEN>"`.
Then just ask your agent, for example: *"Find the 10 most cited papers on LLM agents with tool use since 2023 and give me BibTeX for each."*

## Use it from n8n, Make, Zapier, Python or cURL

**n8n**: import the ready-made workflow from [`n8n-templates/`](https://github.com/dannischros-star/apify-mcp-actors/tree/main/n8n-templates) (schedule, run, de-duplicate,
notify), or call the endpoint below with an *HTTP Request* node using a *Header Auth* credential
(`Authorization: Bearer <APIFY_TOKEN>`).

**cURL** (runs the Actor and returns the dataset items in one call):

```bash
curl -X POST "https://api.apify.com/v2/acts/topaz_anemone~academic-research-mcp-pro/run-sync-get-dataset-items" \
  -H "Authorization: Bearer $APIFY_TOKEN" -H "Content-Type: application/json" \
  -d '{"query": "LLM agents tool use", "sortBy": "citations", "yearFrom": 2023, "maxResults": 10}'
```

**Python** (`pip install apify-client`):

```python
from apify_client import ApifyClient

client = ApifyClient("<APIFY_TOKEN>")
run = client.actor("topaz_anemone/academic-research-mcp-pro").call(run_input={
        "query": "LLM agents tool use",
        "sortBy": "citations",
        "yearFrom": 2023,
        "maxResults": 10
    })
for item in client.dataset(run["defaultDatasetId"]).iterate_items():
    print(item)
```

Every run also writes a `SUMMARY` record to the default key-value store with per-source statistics and timings.

## Pricing

**$0.00499 per returned paper** (event `research-paper`). A 25-paper weekly digest costs about $0.50 per month;
1,000 papers cost $4.99.

## Tips

- **Add a free OpenAlex API key** (`openalexApiKey`). Without a key, OpenAlex searches share a small daily budget with everyone on the same cloud IP; when it runs out the Actor falls back to the other databases automatically.
- Raise `timeBudgetSec` (e.g. 20) for exhaustive overnight runs; keep the default for agents.
- `sortBy: citations` and `newest` require your query terms in the title or abstract, so mega-cited off-topic papers do not sneak in.

## FAQ

**Is this a Google Scholar scraper?** No. It uses open scholarly APIs (OpenAlex, arXiv, PubMed, Crossref, Europe PMC), which are stable, fast and allowed for automated use.

**How are citation counts computed?** From OpenAlex (and Europe PMC/Crossref when higher). Counts differ from Google Scholar, which also counts non-scholarly sources.

**Can I get full texts?** You get `pdfUrl` for open-access papers (arXiv, PubMed Central, publisher OA copies). The Actor does not download PDFs.

## Changelog

**1.1 (2026-11-30)**
- Hard time budget with per-source latency reporting; slow sources no longer stall runs (cloud runs were taking 20+ s).
- OpenAlex quota-aware: no retry storms on shared-IP limits; free single-record enrichment adds citations, OA PDFs and abstracts.
- APA 7 and BibTeX for every paper, Reciprocal Rank Fusion relevance, on-topic gate for citation/date sorts, fixed Crossref open-access false positives.

## Support and feedback

Found a bug or need a field? Open an issue on the **Issues** tab of this Actor; fixes usually ship within days.
Source code and n8n templates: [github.com/dannischros-star/apify-mcp-actors](https://github.com/dannischros-star/apify-mcp-actors).
