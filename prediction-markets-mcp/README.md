# Prediction Markets Live Odds & Arbitrage API (MCP Ready)

Real-time, normalized prediction market probabilities, bid/ask spreads, 24h volume, and liquidity across **Polymarket**, **Kalshi** (CFTC-regulated US exchange), and **Manifold Markets** — in a single zero-CAPTCHA API call built for **AI agents (MCP)**, **forecasting bots**, and **n8n alerts**.

## Key Features

- **3 Live Venues, 1 Unified Schema**: Compare implied probabilities (`yesProbability`, `noProbability`, `yesBid`, `yesAsk`, `spread`), `volume24h`, `volumeTotal`, `liquidity`, and `closeTimeIso` side-by-side across Polymarket, Kalshi, and Manifold.
- **Signal-First Kalshi Filtering**: Automatically queries headline `/events` and excludes noisy multi-leg sports parlays (`KXMVE*`) by default so agents receive clean macro, politics, crypto, and tech markets.
- **Zero CAPTCHA & 256 MB RAM**: Direct public REST JSON APIs with retries and Limited Permissions — finishes in ~2–4 seconds.
- **Pay-Per-Event**: `$0.00199` per `market-quote` (`$1.99` per 1,000 quotes).

## Example Input

```json
{
  "query": "Fed",
  "platforms": ["polymarket", "kalshi", "manifold"],
  "minVolumeUsd": 1000,
  "excludeParlays": true,
  "sortBy": "volume_24h",
  "maxResults": 30
}
```
