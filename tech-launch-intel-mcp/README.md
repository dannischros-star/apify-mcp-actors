# AI & Dev Trend Radar: Hacker News, GitHub, Hugging Face Papers, Dev.to & Lobsters

One **balanced feed of what developers and AI researchers are talking about right now**: Hacker News stories,
breakout GitHub repositories, Hugging Face Daily Papers, Dev.to articles and Lobsters, scored so that no single
source drowns the others, with **velocity** (points or stars per day) and **cross-source confirmation**.

**$1.99 per 1,000 signals** · public APIs · typically 1-3 s · 256 MB · limited permissions

## Why this radar

- **Balanced ranking**: `normalizedScore` (0-100) compares each item with its own source (60% score percentile, 40% velocity percentile, shrunk for tiny samples), so 1,500 GitHub stars do not bury a 300-point Show HN.
- **Breakout detection**: `velocityPerDay` and `sortBy: velocity` surface what is accelerating, not just what is old and big.
- **Cross-source confirmation**: a repo or paper that is also on Hacker News or Lobsters is merged into one signal with `alsoOn` and a boost.
- **Topic search everywhere**: one keyword (`MCP`, `local LLM`, `Rust`, `vector database`) is applied to all sources, including Hugging Face paper search.

## Quick start

```json
{ "query": "MCP", "lookbackDays": 7, "maxResults": 30 }
```

```json
{ "sortBy": "velocity", "lookbackDays": 3, "sources": ["github", "hackernews"], "githubLanguage": "rust" }
```

## Output example (real data)

```json
{
  "source": "hackernews",
  "signalType": "story",
  "id": "50653477",
  "title": "Google Will Make AI Agents Use Its MCP Servers. The Gmail One Can't Send Email",
  "summary": null,
  "author": "ritzaco",
  "score": 427,
  "commentCount": 339,
  "tags": [
    "story"
  ],
  "publishedAt": "2026-11-26T09:44:23Z",
  "url": "https://techstackups.com/articles/google-workspace-ai-agents-mcp/",
  "discussionUrl": "https://news.ycombinator.com/item?id=50653477",
  "ageHours": 102.8,
  "velocityPerDay": 99.69,
  "normalizedScore": 87.5,
  "alsoOn": []
}
```

## Use cases

- **Daily AI/dev digest** to Slack, Discord or email (n8n template included).
- **Developer relations and product marketing**: catch launches and discussions about your category early.
- **VC and scouting**: breakout open-source projects before they trend everywhere.
- **AI agents**: "What are developers excited about this week in agent frameworks?"

## Use it from AI agents (MCP)

This Actor runs with **limited permissions**, so it is available to AI agents through the hosted Apify MCP server
and can even be paid for by agents over x402. Add it as a dedicated tool named `topaz_anemone--tech-launch-intel-mcp`:

**Claude Desktop / Cursor / Windsurf / VS Code** (`mcp.json` or the app's MCP settings; sign in with OAuth on first use):

```json
{
  "mcpServers": {
    "tech-launch-intel-mcp": {
      "url": "https://mcp.apify.com?tools=topaz_anemone/tech-launch-intel-mcp"
    }
  }
}
```

**Claude Code**:

```bash
claude mcp add --transport http tech-launch-intel-mcp "https://mcp.apify.com?tools=topaz_anemone/tech-launch-intel-mcp"
```

Prefer an API token over OAuth? Add the header `"Authorization": "Bearer <APIFY_TOKEN>"`.
Then just ask your agent, for example: *"What were the biggest AI agent launches and discussions this week across Hacker News, GitHub and Hugging Face?"*

## Use it from n8n, Make, Zapier, Python or cURL

**n8n**: import the ready-made workflow from [`n8n-templates/`](https://github.com/dannischros-star/apify-mcp-actors/tree/main/n8n-templates) (schedule, run, de-duplicate,
notify), or call the endpoint below with an *HTTP Request* node using a *Header Auth* credential
(`Authorization: Bearer <APIFY_TOKEN>`).

**cURL** (runs the Actor and returns the dataset items in one call):

```bash
curl -X POST "https://api.apify.com/v2/acts/topaz_anemone~tech-launch-intel-mcp/run-sync-get-dataset-items" \
  -H "Authorization: Bearer $APIFY_TOKEN" -H "Content-Type: application/json" \
  -d '{"query": "AI agent", "lookbackDays": 7, "maxResults": 20}'
```

**Python** (`pip install apify-client`):

```python
from apify_client import ApifyClient

client = ApifyClient("<APIFY_TOKEN>")
run = client.actor("topaz_anemone/tech-launch-intel-mcp").call(run_input={
        "query": "AI agent",
        "lookbackDays": 7,
        "maxResults": 20
    })
for item in client.dataset(run["defaultDatasetId"]).iterate_items():
    print(item)
```

Every run also writes a `SUMMARY` record to the default key-value store with per-source statistics and timings.

## Pricing

**$0.00199 per returned signal** (event `tech-signal`). A daily 30-item digest costs about $1.80 per month.

## FAQ

**Why is a GitHub repo with fewer stars ranked above a bigger one?** With balancing on, ranking uses percentiles within each source plus velocity, so a fast-growing new repo can outrank a slow one. Set `balanceSources` to `false` for raw ordering.

**Do I need a GitHub token?** No. Add one (no scopes needed) only for very frequent schedules to raise GitHub's search limits.

**Is Product Hunt included?** Not yet; its API requires an application token. Hacker News `Show HN` / `Launch HN` posts are labeled with `signalType`.

## Changelog

**1.1 (2026-11-30)**
- Balanced per-source scoring (`balanceSources`, default on), velocity per day and `sortBy: velocity`.
- Cross-source merge with `alsoOn`, new Lobsters source, Hugging Face paper search and multi-day Daily Papers.
- SUMMARY now reports the source mix and cross-source confirmations.

## Support and feedback

Found a bug or need a field? Open an issue on the **Issues** tab of this Actor; fixes usually ship within days.
Source code and n8n templates: [github.com/dannischros-star/apify-mcp-actors](https://github.com/dannischros-star/apify-mcp-actors).
