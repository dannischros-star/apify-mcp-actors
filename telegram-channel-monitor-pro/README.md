# Telegram Public Channel Monitor & Keyword Scraper (No Login · n8n & MCP Ready)

Extract messages, view counts, reactions, links, hashtags, and media metadata from **any public Telegram channel** — with **zero phone numbers, zero session strings, zero ban risk**, and **built-in pre-filtering** to slash downstream n8n and LLM token costs by up to 80%.

## Why Choose This Actor?

- **No Login / No Phone Ban Risk**: Reads Telegram's official public web preview (`t.me/s/`) over lightweight HTTP — runs in **256 MB RAM** in seconds.
- **Pay Only for Matching Signal (`$0.99 / 1,000 matching messages`)**: Pre-filter with `includeKeywords`, `excludeKeywords`, `regexPattern`, `minViews`, `sinceDate`, or `sinceMessageId`. Dropped noise is **never charged**.
- **Built for Incremental Monitoring (n8n / Make / Cron)**: Pass `sinceMessageId` (from the `SUMMARY` Key-Value Store record `latestMessageId`) or `sinceDate` to fetch **only new posts** on every scheduled run.
- **Compact LLM / MCP Mode**: Enable `compactLlmMode: true` to return lean, token-efficient JSON ready for Claude, Cursor, or OpenAI agents via the official **Apify MCP Server** (`Limited permissions` compliant).

## Example Input

```json
{
  "channels": ["durov", "telegram"],
  "maxMessagesPerChannel": 25,
  "sinceDate": "2026-11-01",
  "includeKeywords": ["AI", "update", "launch"],
  "minViews": 10000,
  "compactLlmMode": false
}
```

## Example Output

```json
{
  "channel": "durov",
  "channelTitle": "Pavel Durov",
  "channelSubscribers": 9850000,
  "messageId": 577,
  "url": "https://t.me/durov/577",
  "publishedAt": "2026-11-28T17:02:19+00:00",
  "text": "Example public post text...",
  "views": 647000,
  "totalReactions": 23270,
  "mediaTypes": ["video"],
  "forwardedFrom": null,
  "hashtags": [],
  "mentions": [],
  "links": ["https://t.me/example"]
}
```

## Use with AI Agents (MCP) & n8n

- **MCP (`mcp.apify.com`)**: Runs under **Limited permissions**, making it automatically discoverable and callable by Claude Desktop, Cursor, and Windsurf agents.
- **n8n Scheduled Alerts**: Trigger every 30–60 minutes → pass `sinceDate` or stored `latestMessageId` → receive only matching posts → send directly to Slack, Discord, Google Sheets, or an LLM summarizer.

## Scope & Limitations

- Supports **public Telegram channels** that have public web preview enabled (`t.me/s/<handle>`). Private groups, invite-only channels, and direct messages are intentionally unsupported.
