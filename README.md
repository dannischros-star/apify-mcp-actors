# Apify MCP & Data Actors Portfolio

Lightweight, zero-CAPTCHA, **Limited-Permissions** Apify Actors built for **AI Agents (`mcp.apify.com`)**, **n8n**, and **REST API** workflows — running in **256 MB RAM**.

## Actors Included

| Actor | Folder | Description |
|---|---|---|
| **Telegram Public Channel Monitor** | `telegram-channel-monitor-pro/` | Zero-login Telegram public channel scraper & incremental delta monitor (`sinceMessageId`, `sinceDate`, keyword/regex pre-filters, `compactLlmMode`). |
| **SEC EDGAR Filings & Form D MCP** | `sec-edgar-filings-mcp/` | Official SEC EDGAR Form D startup funding rounds (parsed XML USD amounts & executives), 10-K/10-Q/8-K/Form 4/13F filings, full-text EFTS search, and XBRL financials. |
| **TradingView Technical Screener MCP** | `tradingview-screener-mcp/` | Multi-market TradingView screener for US/Global stocks, Crypto, and Forex with RSI, MACD, SMA, ADX, P/E, market cap, and `STRONG_BUY`/`SELL` ratings. |

## n8n Workflow Templates

See `n8n-templates/` for ready-to-import scheduled n8n JSON workflows.
