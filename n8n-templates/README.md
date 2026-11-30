# n8n workflow templates

Ready-to-import n8n workflows for the six Actors in this repository. Each one is production-shaped:
schedule, a single **Your settings** node for everything you may want to change, the Actor call, de-duplication
across executions, formatting, delivery and canvas notes that explain setup.

| File | What it does | Delivers to | Schedule |
|---|---|---|---|
| `01_telegram_signal_monitor.json` | Keyword alerts from public Telegram channels, incremental (never the same post twice) | Telegram + Google Sheets | every 15 min |
| `02_sec_form_d_funding_alert.json` | New startup funding rounds from SEC Form D, funds and real-estate vehicles filtered out | Slack digest + Google Sheets | weekdays 08:00 |
| `03_tradingview_unusual_volume.json` | Stock/crypto screener alerts (unusual volume, 52-week highs, ...) | Slack | weekdays 14:00 UTC |
| `04_academic_literature_digest.json` | Weekly digest of new papers with citations, PDFs, APA and BibTeX | Gmail (HTML) | Mondays 07:00 |
| `05_prediction_market_odds_alert.json` | Polymarket vs Kalshi vs Manifold arbitrage and price-gap alerts | Telegram | every 30 min |
| `06_tech_launch_radar.json` | Daily AI and developer trend digest (HN, GitHub, HF Papers, Dev.to, Lobsters) | Slack | daily 09:00 |

## Import

1. In n8n: **Workflows > Import from File** (or paste the JSON into the canvas).
2. Create one **Header Auth** credential for Apify: name `Authorization`, value `Bearer <your Apify API token>`
   (Apify Console > Settings > API & Integrations). Select it in the **Run Actor and get results** node.
   The workflows never put the token in a URL and do not rely on `$env`, so they work on n8n Cloud.
3. Connect the destination credential (Telegram, Slack, Gmail or Google Sheets) and fill **Your settings**.
4. Run once manually, then activate.

The Actor calls use `run-sync-get-dataset-items`, which returns the dataset items directly, so every downstream node
receives one item per result. Costs are pay-per-event (see each Actor's README); filtered-out results are free.
