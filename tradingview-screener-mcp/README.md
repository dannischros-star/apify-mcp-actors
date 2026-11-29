# TradingView Stock, Crypto & Forex Technical Screener API (MCP Ready)

Run real-time technical & fundamental scans across **US/Global Stocks (20,000+ symbols), Crypto (60,000+ pairs), and Forex** in under **1 second** — priced at **`$4.99 / 1,000 symbols`** (10× cheaper than legacy `$50/1k` screeners).

## Key Capabilities

- **9 Global Markets**: `america`, `crypto`, `forex`, `china`, `hongkong`, `japan`, `uk`, `germany`, `india`.
- **7 Built-In Strategy Presets**: `top_gainers`, `top_losers`, `unusual_volume` (>2× 10d avg), `oversold_rsi` (RSI < 30), `overbought_rsi` (RSI > 70), `value_large_cap` (MCap >$10B & P/E < 20), `strong_buy_momentum`.
- **Direct Ticker Lookup**: Pass `"symbols": ["NASDAQ:AAPL", "NASDAQ:NVDA"]` to fetch live price, RSI(14), MACD, SMA 20/50/200, ADX, P/E, market cap, and `technicalRating` (`STRONG_BUY` / `BUY` / `NEUTRAL` / `SELL` / `STRONG_SELL`).
- **Ultra-Fast & AI-Agent Ready**: Pure JSON API, zero browser overhead, **256 MB RAM**, **Limited permissions** enabled for native `mcp.apify.com` discovery by Claude, Cursor, and n8n agents.

## Example Input

```json
{
  "market": "america",
  "preset": "unusual_volume",
  "minMarketCapUsd": 2000000000,
  "maxResults": 20
}
```

## Example Output

```json
{
  "symbol": "NASDAQ:AAPL",
  "ticker": "AAPL",
  "name": "Apple Inc.",
  "exchange": "NASDAQ",
  "market": "america",
  "close": 358.54,
  "changePct": 0.832,
  "volume": 22683910,
  "relativeVolume10d": 0.483,
  "marketCapUsd": 5210368529606.0,
  "peRatioTtm": 39.95,
  "rsi14": 60.2,
  "macd": 3.3647,
  "recommendScore": 0.603,
  "technicalRating": "STRONG_BUY",
  "sector": "Electronic Technology",
  "chartUrl": "https://www.tradingview.com/symbols/NASDAQ-AAPL/"
}
```
