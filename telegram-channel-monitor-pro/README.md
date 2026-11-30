# Telegram Channel Scraper & Keyword Monitor (No Login)

Read and monitor **public Telegram channels without a phone number, account, session file or proxy**. Filter posts
by keyword, regex, date or views *before* they are charged, and switch on **incremental mode** so every scheduled
run returns only posts you have not seen yet. Clean JSON for n8n, Make, Zapier, Google Sheets and AI agents (MCP).

**$0.99 per 1,000 posts** · pay only for posts that pass your filters · no subscription · 256 MB · limited permissions

## Why this Telegram scraper

- **Zero setup, zero ban risk**: reads the public web preview (`t.me/s/<channel>`); no API ID, no phone number, no MTProto session.
- **Never pay twice for the same post**: incremental mode stores one cursor per channel in a key-value store; the next run stops at the cursor.
- **Filters run before charging**: whole-word keyword matching (`AI` does not fire on "said", `SOL` not on "solution"), exclude words, regex, minimum views, since-date.
- **Fast multi-channel monitors**: channels are scanned in parallel (default 4 at a time).
- **LLM-ready output**: `compactLlmMode` trims each post to the fields an agent needs and cuts tokens by about 60%; `matchedKeywords` tells you why a post matched.

| | Typical Telegram scrapers on Apify Store | **This Actor** |
|---|---|---|
| Price per 1,000 posts | about $5.00 | **$0.99** |
| Login / phone number | often required | **not needed** |
| Re-charging old posts on schedules | common | **never (incremental cursors)** |
| Keyword filtering before billing | rarely | **yes, whole-word aware** |

## Quick start

1. Click **Try for free** and keep the prefilled channels, or paste your own (`durov`, `@telegram`, `https://t.me/s/bbcworld`).
2. Add keywords (optional) and press **Start**. Results appear in the **Output** tab in a few seconds.
3. For a monitor, turn on **Incremental mode** and create a **Schedule** (e.g. every 15 minutes).

```json
{
  "channels": ["durov", "telegram"],
  "includeKeywords": ["AI", "update", "$TON"],
  "excludeKeywords": ["giveaway"],
  "incrementalMode": true,
  "stateStoreName": "my-telegram-alerts",
  "compactLlmMode": true
}
```

## Output example

Real post returned by the Actor (compact mode):

```json
{
  "channel": "durov",
  "messageId": 578,
  "publishedAt": "2026-11-29T11:36:19+00:00",
  "views": 785000,
  "totalReactions": 26880,
  "text": "🇪🇸 In February, we warned users in Spain about Sánchez’s attacks on digital freedom.\n\nNow his regulator is “investigating” Telegram — claiming our warning may h …",
  "url": "https://t.me/durov/578",
  "mediaTypes": [
    "link_preview"
  ],
  "forwardedFrom": null
}
```

Full mode adds `channelTitle`, `channelSubscribers`, `reactions`, `replyToUrl`, `hashtags`, `mentions` and `links`.
The **SUMMARY** record lists, per channel, pages read, posts scanned and matched, the stop reason
(`cursor_reached`, `since_date`, `max_messages`, `no_public_preview`, ...) and the cursor before and after the run.

## How incremental mode works

1. On each run the Actor loads `cursor-<channel>` from the key-value store you name in `stateStoreName`
   (created automatically in your account; limited-permission Actors may create and reuse their own stores).
2. It reads the channel newest-first and stops at the first post at or below the cursor.
3. After the channel is done it saves the newest post ID it scanned (matching or not), so filtered-out posts are not re-read either.

Use one store name per independent monitor (e.g. `crypto-alerts`, `ai-news`). Delete the store to start over.

## Use cases

- **Crypto and trading signals**: watch announcement channels for tickers (`$BTC`, `$SOL`), listings or exploits and push them to Slack/Telegram in seconds.
- **News and OSINT monitoring**: track government, media and conflict channels with keyword and regex rules.
- **Brand and competitor tracking**: get every mention of your product in public communities.
- **AI agent context**: let Claude, GPT or a LangGraph agent read the latest posts of a channel on demand through MCP.

## Use it from AI agents (MCP)

This Actor runs with **limited permissions**, so it is available to AI agents through the hosted Apify MCP server
and can even be paid for by agents over x402. Add it as a dedicated tool named `topaz_anemone--telegram-channel-monitor-pro`:

**Claude Desktop / Cursor / Windsurf / VS Code** (`mcp.json` or the app's MCP settings; sign in with OAuth on first use):

```json
{
  "mcpServers": {
    "telegram-channel-monitor-pro": {
      "url": "https://mcp.apify.com?tools=topaz_anemone/telegram-channel-monitor-pro"
    }
  }
}
```

**Claude Code**:

```bash
claude mcp add --transport http telegram-channel-monitor-pro "https://mcp.apify.com?tools=topaz_anemone/telegram-channel-monitor-pro"
```

Prefer an API token over OAuth? Add the header `"Authorization": "Bearer <APIFY_TOKEN>"`.
Then just ask your agent, for example: *"Check the durov and telegram channels for any new posts about AI since yesterday and summarize them."*

## Use it from n8n, Make, Zapier, Python or cURL

**n8n**: import the ready-made workflow from [`n8n-templates/`](https://github.com/dannischros-star/apify-mcp-actors/tree/main/n8n-templates) (schedule, run, de-duplicate,
notify), or call the endpoint below with an *HTTP Request* node using a *Header Auth* credential
(`Authorization: Bearer <APIFY_TOKEN>`).

**cURL** (runs the Actor and returns the dataset items in one call):

```bash
curl -X POST "https://api.apify.com/v2/acts/topaz_anemone~telegram-channel-monitor-pro/run-sync-get-dataset-items" \
  -H "Authorization: Bearer $APIFY_TOKEN" -H "Content-Type: application/json" \
  -d '{"channels": ["durov"], "includeKeywords": ["AI"], "incrementalMode": true, "compactLlmMode": true}'
```

**Python** (`pip install apify-client`):

```python
from apify_client import ApifyClient

client = ApifyClient("<APIFY_TOKEN>")
run = client.actor("topaz_anemone/telegram-channel-monitor-pro").call(run_input={
        "channels": [
            "durov"
        ],
        "includeKeywords": [
            "AI"
        ],
        "incrementalMode": true,
        "compactLlmMode": true
    })
for item in client.dataset(run["defaultDatasetId"]).iterate_items():
    print(item)
```

Every run also writes a `SUMMARY` record to the default key-value store with per-source statistics and timings.

## Pricing

You pay **$0.00099 per post returned** (event `channel-message`) plus Apify's tiny run start fee. Posts removed by
your filters are free. Examples: 1,000 posts = $0.99; a 20-channel monitor every 15 minutes that finds 300 new
matching posts a day costs about $9 per month. The Apify free plan ($5 of monthly credit) covers roughly 5,000 posts.

## Input reference

| Field | What it does |
|---|---|
| `channels` | Usernames or links of public channels. |
| `maxMessagesPerChannel` | Cap on returned posts per channel per run (newest first). |
| `incrementalMode`, `stateStoreName` | Only new posts since the last run, cursors kept in the named store. |
| `includeKeywords`, `excludeKeywords`, `keywordMatch` | Any-match include list, exclude list, whole-word or substring matching. |
| `regexPattern`, `minViews`, `sinceDate`, `sinceMessageId` | Extra pre-billing filters. |
| `compactLlmMode` | Lean records for LLMs and n8n. |
| `channelConcurrency`, `maxPagesPerChannel`, `requestDelayMs` | Speed and politeness controls. |

## FAQ

**Do I need a Telegram account, API ID or phone number?** No. The Actor reads the same public preview pages anyone can open at `t.me/s/<channel>`.

**Can it read private groups or chats?** No. Only public channels with a web preview are supported; others are reported as `no_public_preview`.

**How do I avoid duplicates in Google Sheets or Slack?** Turn on incremental mode; each post is returned once per state store. The included n8n template also de-duplicates by `url`.

**How fast is it?** A typical run over a few channels finishes in 2-5 seconds.

**Is scraping public Telegram channels legal?** The Actor only reads publicly available pages without logging in. You are responsible for how you use the data (e.g. GDPR); do not collect personal data you have no legitimate reason to process.

## Changelog

**1.1 (2026-11-30)**
- Incremental mode with per-channel cursors in a named key-value store (no double charging on schedules).
- Whole-word keyword matching and `matchedKeywords` in the output.
- Parallel channel scanning, per-channel stop reasons in SUMMARY, clearer input sections.

## Support and feedback

Found a bug or need a field? Open an issue on the **Issues** tab of this Actor; fixes usually ship within days.
Source code and n8n templates: [github.com/dannischros-star/apify-mcp-actors](https://github.com/dannischros-star/apify-mcp-actors).
