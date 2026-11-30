# SEC EDGAR API: Form D Funding Rounds, Insider Trades & XBRL Financials

Official SEC EDGAR data as clean JSON, ready for spreadsheets, CRMs, quant notebooks and AI agents:

- **Form D funding rounds**: who just raised, how much (offering and sold amounts), industry, investors count and executives, with **pooled investment funds filtered out**.
- **Form 4 insider trades**: open-market buys and sells with shares, price, **dollar value**, insider role and the **Rule 10b5-1 plan flag**, for one company or **across the whole market**.
- **Company filings**: 10-K, 10-Q, 8-K (with human-readable item labels), S-1, 13F and more.
- **XBRL financials**: annual or true 3-month quarterly revenue, margins, net income, EPS, free cash flow, balance sheet and YoY growth.
- **Full-text search** across all EDGAR filings.

**$4.99 per 1,000 records** · official free SEC APIs only · SEC fair-access rate limit respected · 256 MB · limited permissions

| | Typical Form D / EDGAR tools on Apify Store | **This Actor** |
|---|---|---|
| Price per 1,000 records | up to $80 | **$4.99** |
| Funding amounts and executives | sometimes | **parsed from the official XML** |
| Fund vehicles filtered out | no | **yes (default)** |
| Insider trades with $ value and 10b5-1 flag | rarely | **yes** |
| Quarterly XBRL without YTD mix-ups | rarely | **yes (SEC calendar frames)** |

## Quick start

Daily **startup funding alert** ($1M+ rounds mentioning AI in the last 7 days):

```json
{ "mode": "form_d_funding", "query": "AI", "minOfferingUsd": 1000000, "lookbackDays": 7, "maxResults": 50 }
```

Daily **insider-buying scan** (open-market purchases of $100k+ in the last 2 days, whole market):

```json
{ "mode": "insider_trades", "transactionCodes": ["P"], "minTransactionValueUsd": 100000, "lookbackDays": 2, "maxFilingsToScan": 300 }
```

Quarterly financials:

```json
{ "mode": "company_financials", "tickerOrCik": "NVDA", "fiscalPeriod": "quarterly", "maxResults": 8 }
```

## Output examples (real data)

Form D funding round:

```json
{
  "mode": "form_d_funding",
  "entityName": "Energea Global LLC",
  "cik": "0002035316",
  "form": "D",
  "filingDate": "2026-11-30",
  "accessionNumber": "0002035316-26-000014",
  "location": "CHESTER, CT",
  "industryGroup": "Other Banking and Financial Services",
  "totalOfferingAmountUsd": 20000000.0,
  "totalAmountSoldUsd": 150000.0,
  "executives": [
    "Michael Silvestrini (Executive Officer, Director)",
    "Christopher Sattler (Executive Officer, Director)",
    "Gray Reinhard (Executive Officer, Director)",
    "…"
  ],
  "filingUrl": "https://www.sec.gov/Archives/edgar/data/2035316/000203531626000014/primary_doc.xml",
  "secCompanyUrl": "https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=0002035316",
  "entityType": "Limited Liability Company",
  "yearOfInc": null,
  "jurisdiction": "DELAWARE",
  "revenueRange": "$5,000,001 - $25,000,000",
  "isAmendment": false,
  "dateOfFirstSale": "2026-11-24",
  "exemptions": [
    "06c"
  ],
  "minimumInvestmentUsd": 50000.0,
  "totalRemainingUsd": 19850000.0,
  "isIndefiniteOffering": false,
  "totalInvestorsCount": 2,
  "xmlUrl": "https://www.sec.gov/Archives/edgar/data/2035316/000203531626000014/primary_doc.xml",
  "isPooledInvestmentFund": false,
  "isNewRound": true
}
```

Form 4 insider purchase:

```json
{
  "mode": "insider_trades",
  "issuerName": "SCHMID Group N.V.",
  "issuerTicker": "SHMD",
  "issuerCik": "0001987240",
  "insiderName": "Speth Ralf",
  "insiderCik": "0001881975",
  "insiderRoles": [
    "Director"
  ],
  "otherReportingOwners": [],
  "isRule10b5_1Plan": false,
  "securityTitle": "Ordinary Shares",
  "isDerivative": false,
  "transactionDate": "2026-11-25",
  "transactionCode": "P",
  "transactionCodeLabel": "Open-market purchase",
  "acquiredDisposed": "A",
  "shares": 63689.0,
  "pricePerShareUsd": 1.81,
  "valueUsd": 115277.09,
  "sharesOwnedAfter": 333000.0,
  "directOrIndirect": "D",
  "exercisePriceUsd": null,
  "form": "4",
  "filingDate": "2026-11-30",
  "accessionNumber": "0001881975-26-000005",
  "filingUrl": "https://www.sec.gov/Archives/edgar/data/1881975/000188197526000005/primary_doc.xml"
}
```

XBRL annual financials:

```json
{
  "mode": "company_financials",
  "entityName": "NVIDIA CORP",
  "cik": "0001045810",
  "calendarFrame": "CY2025",
  "periodType": "annual",
  "periodStart": "2025-01-27",
  "periodEnd": "2026-01-25",
  "fiscalYear": 2026,
  "fiscalPeriod": "FY",
  "form": "10-K",
  "filingDate": "2026-02-25",
  "accessionNumber": "0001045810-26-000021",
  "revenueUsd": 215938000000,
  "grossProfitUsd": 153463000000,
  "operatingIncomeUsd": 130387000000,
  "netIncomeUsd": 120067000000,
  "epsDilutedUsd": 4.9,
  "epsBasicUsd": 4.93,
  "rndExpenseUsd": 18497000000,
  "operatingCashFlowUsd": 102718000000,
  "capexUsd": 6042000000,
  "assetsUsd": 206803000000,
  "liabilitiesUsd": 49510000000,
  "cashAndEquivalentsUsd": 10605000000,
  "stockholdersEquityUsd": 157293000000,
  "longTermDebtUsd": 7469000000,
  "freeCashFlowUsd": 96676000000,
  "grossMarginPct": 71.07,
  "operatingMarginPct": 60.38,
  "netMarginPct": 55.6,
  "revenueYoYPct": 65.47,
  "netIncomeYoYPct": 64.75,
  "epsDilutedYoYPct": 66.67,
  "filingUrl": "https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=0001045810&type=10-&dateb=&owner=include&count=40",
  "ticker": "NVDA"
}
```

Dataset views: **Form D funding rounds**, **Insider trades** and **XBRL financials** give you clean tables in the Console and in the API (`?view=insiders`).

## Use cases

- **VC and startup deal flow**: every new round in your sector, with amounts and founders, before it hits the news.
- **Insider-buying strategies**: cluster buys by directors and CEOs, excluding pre-planned 10b5-1 trades.
- **Fundamental screens and dashboards**: margins, growth and FCF for watchlists in Google Sheets or Notion.
- **AI research agents**: give an LLM grounded, citable SEC data through MCP.

## Use it from AI agents (MCP)

This Actor runs with **limited permissions**, so it is available to AI agents through the hosted Apify MCP server
and can even be paid for by agents over x402. Add it as a dedicated tool named `topaz_anemone--sec-edgar-filings-mcp`:

**Claude Desktop / Cursor / Windsurf / VS Code** (`mcp.json` or the app's MCP settings; sign in with OAuth on first use):

```json
{
  "mcpServers": {
    "sec-edgar-filings-mcp": {
      "url": "https://mcp.apify.com?tools=topaz_anemone/sec-edgar-filings-mcp"
    }
  }
}
```

**Claude Code**:

```bash
claude mcp add --transport http sec-edgar-filings-mcp "https://mcp.apify.com?tools=topaz_anemone/sec-edgar-filings-mcp"
```

Prefer an API token over OAuth? Add the header `"Authorization": "Bearer <APIFY_TOKEN>"`.
Then just ask your agent, for example: *"Which NVIDIA insiders sold stock in the last 90 days, how much was it worth, and were the sales under 10b5-1 plans?"*

## Use it from n8n, Make, Zapier, Python or cURL

**n8n**: import the ready-made workflow from [`n8n-templates/`](https://github.com/dannischros-star/apify-mcp-actors/tree/main/n8n-templates) (schedule, run, de-duplicate,
notify), or call the endpoint below with an *HTTP Request* node using a *Header Auth* credential
(`Authorization: Bearer <APIFY_TOKEN>`).

**cURL** (runs the Actor and returns the dataset items in one call):

```bash
curl -X POST "https://api.apify.com/v2/acts/topaz_anemone~sec-edgar-filings-mcp/run-sync-get-dataset-items" \
  -H "Authorization: Bearer $APIFY_TOKEN" -H "Content-Type: application/json" \
  -d '{"mode": "insider_trades", "tickerOrCik": "NVDA", "transactionCodes": ["P", "S"], "lookbackDays": 90}'
```

**Python** (`pip install apify-client`):

```python
from apify_client import ApifyClient

client = ApifyClient("<APIFY_TOKEN>")
run = client.actor("topaz_anemone/sec-edgar-filings-mcp").call(run_input={
        "mode": "insider_trades",
        "tickerOrCik": "NVDA",
        "transactionCodes": [
            "P",
            "S"
        ],
        "lookbackDays": 90
    })
for item in client.dataset(run["defaultDatasetId"]).iterate_items():
    print(item)
```

Every run also writes a `SUMMARY` record to the default key-value store with per-source statistics and timings.

## Pricing

**$0.00499 per returned record** (event `sec-record`). Filtered-out filings are free. Examples: a daily Form D alert
returning 20 rounds costs about $3 per month; 1,000 insider transactions cost $4.99.

## FAQ

**Where does the data come from?** Only from SEC's official, free endpoints: `efts.sec.gov` (full-text search), `data.sec.gov` (submissions and XBRL company facts) and the EDGAR archives.

**Why are funds and real-estate vehicles excluded by default?** Most Form D filings are fund vehicles (VC, PE, hedge funds) or real-estate syndications. By default the Actor drops the `Pooled Investment Fund` group (`excludePooledFunds`) and the `Investing`, `Other Real Estate`, `REITS and Finance`, `Residential` and `Commercial` groups (`excludeIndustryGroups`), which leaves operating companies that are actually raising. Set `excludePooledFunds` to `false` and clear `excludeIndustryGroups` to keep everything.

**What do the Form 4 transaction codes mean?** `P` open-market purchase, `S` sale, `A` grant, `M` option exercise, `F` shares withheld for taxes, `G` gift. The output includes a plain-English `transactionCodeLabel`.

**Why can quarterly revenue differ from a 10-Q headline?** 10-Qs report 3-month and year-to-date values; this Actor uses SEC's calendar frames (e.g. `CY2026Q2`) so you always get the 3-month figure.

**Does it respect SEC rate limits?** Yes. A shared limiter keeps requests below 8 per second and the requests declare a User-Agent with contact email, as SEC asks. You can set your own `contactEmail`.

## Changelog

**1.1 (2026-11-30)**
- New `insider_trades` mode (per company or market-wide) with dollar values, roles and the 10b5-1 flag.
- Form D: funds and real-estate vehicles excluded by default, include/exclude industry filters, adaptive paging for selective filters, parallel XML parsing, cleaner executive names.
- XBRL rebuilt on SEC calendar frames: no year-to-date mix-ups, margins, free cash flow and YoY growth.
- 8-K item labels, per-mode dataset views, SEC-compliant shared rate limiter.

## Support and feedback

Found a bug or need a field? Open an issue on the **Issues** tab of this Actor; fixes usually ship within days.
Source code and n8n templates: [github.com/dannischros-star/apify-mcp-actors](https://github.com/dannischros-star/apify-mcp-actors).
