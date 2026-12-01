# Apify MCP & Data Actors: Telegram, SEC EDGAR, TradingView, Prediction Markets, Academic Papers, Tech Trends

[![Apify Data Tools MCP connector](https://glama.ai/mcp/connectors/io.github.dannischros-star/apify-data-tools-mcp/badges/score.svg)](https://glama.ai/mcp/connectors/io.github.dannischros-star/apify-data-tools-mcp)

Six lightweight [Apify](https://apify.com/topaz_anemone) Actors that turn public data sources into clean JSON for
**AI agents (MCP)**, **n8n / Make / Zapier** workflows and plain REST calls. All of them use direct public APIs (no
browsers, no logins, no proxies), run in **256 MB** with **limited permissions**, and charge per result
(pay-per-event), so filtered-out data is free.

| Actor | Job it does | Price |
|---|---|---|
| [Telegram Channel Scraper & Keyword Monitor](https://apify.com/topaz_anemone/telegram-channel-monitor-pro) | Public channel posts without login; keyword/regex filters before billing; incremental cursors so schedules never pay twice | $0.99 / 1k posts |
| [SEC EDGAR API: Form D, Insider Trades & XBRL](https://apify.com/topaz_anemone/sec-edgar-filings-mcp) | New startup funding rounds, Form 4 insider buys/sells with $ value and 10b5-1 flag, filings, frame-based financials | $4.99 / 1k records |
| [TradingView Screener API](https://apify.com/topaz_anemone/tradingview-screener-mcp) | 15 strategy presets across US/global stocks, crypto and forex; 1-minute to monthly timeframes; trend signals | $4.99 / 1k symbols |
| [Polymarket, Kalshi & Manifold Odds + Arbitrage](https://apify.com/topaz_anemone/prediction-markets-mcp) | Normalized live odds plus a conservative cross-platform matcher that flags fee-aware arbitrage | $1.99 / 1k rows |
| [Academic Paper Search API](https://apify.com/topaz_anemone/academic-research-mcp-pro) | OpenAlex, arXiv, PubMed, Crossref, Europe PMC in one call; citations, OA PDFs, APA and BibTeX; time-boxed | $4.99 / 1k papers |
| [AI & Dev Trend Radar](https://apify.com/topaz_anemone/tech-launch-intel-mcp) | Hacker News, GitHub, HF Daily Papers, Dev.to, Lobsters with balanced scoring, velocity and cross-source confirmation | $1.99 / 1k signals |

## Use them from AI agents (MCP)

Add any Actor as a tool through the hosted Apify MCP server (OAuth sign-in on first use):

```json
{
  "mcpServers": {
    "apify-data-tools": {
      "url": "https://mcp.apify.com?tools=topaz_anemone/prediction-markets-mcp,topaz_anemone/sec-edgar-filings-mcp,topaz_anemone/academic-research-mcp-pro"
    }
  }
}
```

Claude Code: `claude mcp add --transport http apify-data-tools "https://mcp.apify.com?tools=topaz_anemone/prediction-markets-mcp"`.
Agents can also pay per run without an Apify account through Apify's x402 / agentic payments (limited-permission Actors only, which all of these are).

## n8n templates

[`n8n-templates/`](n8n-templates) contains six importable, production-shaped workflows (schedule, settings node,
Actor call, cross-execution de-duplication, formatting, Slack/Telegram/Gmail/Google Sheets delivery, canvas notes).

## Repository layout

```
<actor>/
  .actor/actor.json            Actor metadata (title <= 63 chars, 256 MB default memory)
  .actor/input_schema.json     Input UI with sections, defaults and descriptions
  .actor/dataset_schema.json   Output fields and Console table views
  .actor/output_schema.json    Output links (views, SUMMARY record)
  .actor/pay_per_event.json    The pay-per-event event charged by the code
  src/                         Python 3.12+, apify SDK 4.x, httpx
  tests/                       pytest unit tests (+ a few live smoke tests)
n8n-templates/                 Importable n8n workflows
```

Run the tests of one Actor: `cd telegram-channel-monitor-pro && python -m pytest -q`.
