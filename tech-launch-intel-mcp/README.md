# Tech & AI Launch Intelligence API (MCP Ready)

Monitor real-time developer launches, breakout GitHub repositories, Hacker News discussions, Hugging Face Daily Papers, and trending Dev.to posts in one unified JSON stream built for **AI agents (MCP)**, **VC deal-sourcing**, and **n8n alerts**.

## Key Features

- **4 Live Developer & AI Feeds in 1 Call**: Queries **Hacker News (Algolia)**, **GitHub Repositories**, **Hugging Face Daily Papers**, and **Dev.to** in parallel.
- **Unified Signal Schema**: Normalized `source`, `signalType`, `title`, `summary`, `score` (points/stars/upvotes/reactions), `commentCount`, `tags`, `publishedAt`, `url`, and `discussionUrl`.
- **Zero CAPTCHA & 256 MB RAM**: Direct public REST JSON APIs with Limited Permissions — finishes in ~2–4 seconds.
- **Pay-Per-Event**: `$0.00199` per `tech-signal` (`$1.99` per 1,000 signals).

## Example Input

```json
{
  "query": "AI agent",
  "sources": ["hackernews", "github", "huggingface_papers", "devto"],
  "lookbackDays": 14,
  "minScore": 20,
  "sortBy": "score",
  "maxResults": 30
}
```
