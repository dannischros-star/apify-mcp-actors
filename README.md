# Apify MCP & Data Actors Portfolio

Lightweight, zero-CAPTCHA, **Limited-Permissions** Apify Actors built for **AI Agents (`mcp.apify.com`)**, **n8n**, and **REST API** workflows — running in **256 MB RAM** with transparent Pay-Per-Event pricing.

## Actors Included

| Actor | Folder | PPE Event | Description |
|---|---|---|---|
| **Telegram Public Channel Monitor** | `telegram-channel-monitor-pro/` | `channel-message` (`$0.99/1k`) | Zero-login Telegram public channel scraper & incremental delta monitor (`sinceMessageId`, `sinceDate`, keyword/regex pre-filters, `compactLlmMode`). |
| **SEC EDGAR Filings & Form D MCP** | `sec-edgar-filings-mcp/` | `sec-record` (`$4.99/1k`) | Official SEC EDGAR Form D startup funding rounds (parsed XML USD amounts & executives), 10-K/10-Q/8-K/Form 4/13F filings, full-text EFTS search, and XBRL financials. |
| **TradingView Technical Screener MCP** | `tradingview-screener-mcp/` | `screened-symbol` (`$4.99/1k`) | Multi-market TradingView screener for US/Global stocks, Crypto, and Forex with RSI, MACD, SMA, ADX, P/E, market cap, and `STRONG_BUY`/`SELL` ratings. |
| **Academic Research MCP Pro** | `academic-research-mcp-pro/` | `research-paper` (`$4.99/1k`) | 5-in-1 scholarly paper, citation, and Open-Access PDF search across OpenAlex, arXiv, PubMed, Crossref, and Europe PMC with automatic DOI/title deduplication. |
| **Prediction Markets MCP** | `prediction-markets-mcp/` | `market-quote` (`$1.99/1k`) | Real-time cross-platform prediction market odds, bid/ask spreads, 24h volume, and liquidity across Polymarket, Kalshi (CFTC), and Manifold Markets. |
| **Tech Launch Intel MCP** | `tech-launch-intel-mcp/` | `tech-signal` (`$1.99/1k`) | 4-in-1 developer & AI launch radar combining Hacker News (Algolia), breakout GitHub repos, Hugging Face Daily Papers, and Dev.to articles. |

## n8n Workflow Templates

See `n8n-templates/` (`01`–`06`) for ready-to-import scheduled n8n JSON workflows pointing directly to `topaz_anemone~*`.
