# SEC EDGAR Filings, Form D Startup Funding & XBRL Financials API (MCP Ready)

Query **official US SEC EDGAR data** directly from AI agents (Claude, Cursor, Windsurf via Apify MCP), n8n workflows, or REST API — at a fraction of legacy financial API costs (**`$4.99 / 1,000 records`**, vs `$50–$80/1k` competitors).

## 4 Built-In Modes in One Tool

1. **`form_d_funding` — Real-Time Startup Fundraising Tracker**:
   - Searches newly filed SEC Form D & D/A notices by keyword and date window.
   - Automatically parses official `primary_doc.xml` to extract **`totalOfferingAmountUsd`**, **`totalAmountSoldUsd`**, **`minimumInvestmentUsd`**, **`totalInvestorsCount`**, **`industryGroup`**, **`location`**, and **`executives`** (founders/directors).
   - Filter out small rounds with `minOfferingUsd` — filtered filings are never charged.
2. **`company_filings` — 10-K, 10-Q, 8-K, Form 4 & 13F-HR**:
   - Pass any US ticker (`AAPL`, `NVDA`) or CIK and receive direct SEC HTML document links.
3. **`company_financials` — Standardized XBRL Financial Statements**:
   - Extracts annual or quarterly `revenueUsd`, `netIncomeUsd`, `epsDilutedUsd`, `operatingCashFlowUsd`, `assetsUsd`, `liabilitiesUsd`, `cashAndEquivalentsUsd`, and `stockholdersEquityUsd`.
4. **`fulltext_search` — Full-Text Search Across All SEC Filings**:
   - Search exact phrases or risk factors across every public SEC filing using SEC EFTS.

## Example Input (Track $5M+ AI Startup Rounds)

```json
{
  "mode": "form_d_funding",
  "query": "AI",
  "lookbackDays": 30,
  "parseFormDXml": true,
  "minOfferingUsd": 5000000,
  "maxResults": 25
}
```

## Example Output (`form_d_funding`)

```json
{
  "mode": "form_d_funding",
  "entityName": "Acme Quantum AI Inc.",
  "cik": "0001999999",
  "form": "D",
  "filingDate": "2026-11-26",
  "totalOfferingAmountUsd": 15000000,
  "totalAmountSoldUsd": 12500000,
  "industryGroup": "Other Technology",
  "location": "San Francisco, CA",
  "totalInvestorsCount": 14,
  "executives": ["Jane Doe (Executive Officer, Director)"],
  "filingUrl": "https://www.sec.gov/Archives/edgar/data/..."
}
```

## Built for MCP, n8n & Reliability

- **100% Official SEC EDGAR APIs**: Zero browser overhead, zero CAPTCHAs, runs in **256 MB RAM** with built-in SEC fair-access rate limiting.
- **Limited Permissions**: Automatically eligible for `mcp.apify.com` AI agent discovery and autonomous calls.
