"""Unit + live integration tests for sec-edgar-filings-mcp."""
import httpx
from src.edgar import extract_xbrl_financials, parse_form_d_xml

SAMPLE_FORM_D_XML = """<?xml version="1.0"?>
<edgarSubmission>
  <primaryIssuer>
    <cik>0001999999</cik>
    <entityName>Acme Quantum AI Inc.</entityName>
    <issuerAddress><city>San Francisco</city><stateOrCountry>CA</stateOrCountry></issuerAddress>
    <entityType>Corporation</entityType>
    <jurisdictionOfInc>DE</jurisdictionOfInc>
  </primaryIssuer>
  <relatedPersonsList>
    <relatedPersonInfo>
      <relatedPersonName><firstName>Jane</firstName><lastName>Doe</lastName></relatedPersonName>
      <relatedPersonRelationshipList><relationship>Executive Officer</relationship><relationship>Director</relationship></relatedPersonRelationshipList>
    </relatedPersonInfo>
  </relatedPersonsList>
  <offeringData>
    <industryGroup><industryGroupType>Other Technology</industryGroupType></industryGroup>
    <federalExemptionsExclusions><item>06b</item></federalExemptionsExclusions>
    <typeOfFiling><newOrAmendment><isAmendment>false</isAmendment></newOrAmendment></typeOfFiling>
    <minimumInvestmentAccepted>50000</minimumInvestmentAccepted>
    <offeringSalesAmounts>
      <totalOfferingAmount>15000000</totalOfferingAmount>
      <totalAmountSold>12500000</totalAmountSold>
      <totalRemaining>2500000</totalRemaining>
    </offeringSalesAmounts>
    <investors><totalNumberAlreadyInvested>14</totalNumberAlreadyInvested></investors>
  </offeringData>
</edgarSubmission>"""


def test_parse_form_d_xml():
    out = parse_form_d_xml(SAMPLE_FORM_D_XML)
    assert out["entityName"] == "Acme Quantum AI Inc."
    assert out["totalOfferingAmountUsd"] == 15_000_000.0
    assert out["totalAmountSoldUsd"] == 12_500_000.0
    assert out["totalInvestorsCount"] == 14
    assert out["industryGroup"] == "Other Technology"
    assert out["location"] == "San Francisco, CA"
    assert out["executives"] == ["Jane Doe (Executive Officer, Director)"]


def test_live_sec_xbrl_aapl():
    r = httpx.get(
        "https://data.sec.gov/api/xbrl/companyfacts/CIK0000320193.json",
        headers={"User-Agent": "ApifySecEdgarMcpTest/1.0 (test@example.com)"},
        timeout=20,
    )
    assert r.status_code == 200
    rows = extract_xbrl_financials(r.json(), cik="0000320193", fiscal_period="annual", max_results=5)
    assert len(rows) >= 3
    assert any(row.get("revenueUsd") and row["revenueUsd"] > 100_000_000_000 for row in rows)


# ---------------------------------------------------------------- v1.1: Form 4, frames, rate limiter
import asyncio
import time

from src.edgar import extract_xbrl_financials as xbrl, form4_rows, parse_form4_xml
from src.main import RateLimiter

FORM4 = """<?xml version="1.0"?><ownershipDocument><documentType>4</documentType>
<periodOfReport>2026-11-25</periodOfReport>
<issuer><issuerCik>0001826681</issuerCik><issuerName>Palladyne AI Corp.</issuerName><issuerTradingSymbol>PDYN</issuerTradingSymbol></issuer>
<reportingOwner><reportingOwnerId><rptOwnerCik>0002057526</rptOwnerCik><rptOwnerName>Young Michael T.</rptOwnerName></reportingOwnerId>
<reportingOwnerRelationship><isDirector>true</isDirector><isOfficer>1</isOfficer><officerTitle>CFO</officerTitle></reportingOwnerRelationship></reportingOwner>
<aff10b5One>0</aff10b5One>
<nonDerivativeTable>
 <nonDerivativeTransaction><securityTitle><value>Common Stock</value></securityTitle><transactionDate><value>2026-11-25</value></transactionDate>
  <transactionCoding><transactionCode>P</transactionCode></transactionCoding>
  <transactionAmounts><transactionShares><value>12000</value></transactionShares><transactionPricePerShare><value>2.2861</value></transactionPricePerShare>
  <transactionAcquiredDisposedCode><value>A</value></transactionAcquiredDisposedCode></transactionAmounts>
  <postTransactionAmounts><sharesOwnedFollowingTransaction><value>50202</value></sharesOwnedFollowingTransaction></postTransactionAmounts>
  <ownershipNature><directOrIndirectOwnership><value>D</value></directOrIndirectOwnership></ownershipNature></nonDerivativeTransaction>
 <nonDerivativeTransaction><securityTitle><value>Common Stock</value></securityTitle><transactionDate><value>2026-11-25</value></transactionDate>
  <transactionCoding><transactionCode>F</transactionCode></transactionCoding>
  <transactionAmounts><transactionShares><value>500</value></transactionShares><transactionPricePerShare><value>2.30</value></transactionPricePerShare>
  <transactionAcquiredDisposedCode><value>D</value></transactionAcquiredDisposedCode></transactionAmounts></nonDerivativeTransaction>
</nonDerivativeTable></ownershipDocument>"""


def test_parse_form4_and_filter_rows():
    p = parse_form4_xml(FORM4)
    assert p["issuerTicker"] == "PDYN" and p["isRule10b5_1Plan"] is False and len(p["transactions"]) == 2
    buy = p["transactions"][0]
    assert buy["transactionCodeLabel"] == "Open-market purchase" and buy["valueUsd"] == 27433.2
    rows = form4_rows(p, filing={"filingDate": "2026-11-30", "accessionNumber": "x"}, codes={"P"}, min_value=10000,
                      include_derivative=False)
    assert len(rows) == 1 and rows[0]["insiderRoles"] == ["Director", "CFO"] and rows[0]["mode"] == "insider_trades"
    assert form4_rows(p, filing={}, codes={"P"}, min_value=50000, include_derivative=False) == []


def test_xbrl_frames_never_mix_ytd_into_quarters():
    def fact(val, start, end, frame=None, fy=2026, fp="Q2", form="10-Q"):
        e = {"val": val, "start": start, "end": end, "fy": fy, "fp": fp, "form": form, "filed": "2026-08-01", "accn": "a"}
        if frame:
            e["frame"] = frame
        return e

    facts = {"entityName": "Demo", "facts": {"us-gaap": {
        "Revenues": {"units": {"USD": [
            fact(100, "2026-04-01", "2026-06-30", "CY2026Q2"),
            fact(190, "2026-01-01", "2026-06-30"),            # 6-month YTD value with the same end date: no frame
            fact(80, "2025-04-01", "2025-06-30", "CY2025Q2"),
            fact(400, "2025-01-01", "2025-12-31", "CY2025", fp="FY", form="10-K"),
            fact(300, "2024-01-01", "2024-12-31", "CY2024", fp="FY", form="10-K"),
        ]}},
        "GrossProfit": {"units": {"USD": [fact(60, "2026-04-01", "2026-06-30", "CY2026Q2")]}},
        "Assets": {"units": {"USD": [{"val": 999, "end": "2026-06-30", "filed": "2026-08-01"}]}},
    }}}
    q = xbrl(facts, cik="1", fiscal_period="quarterly", max_results=5)
    assert [r["calendarFrame"] for r in q] == ["CY2026Q2", "CY2025Q2"]
    assert q[0]["revenueUsd"] == 100 and q[0]["grossMarginPct"] == 60.0 and q[0]["revenueYoYPct"] == 25.0
    assert q[0]["assetsUsd"] == 999
    a = xbrl(facts, cik="1", fiscal_period="annual", max_results=5)
    assert [r["calendarFrame"] for r in a] == ["CY2025", "CY2024"] and a[0]["revenueYoYPct"] == 33.33


def test_rate_limiter_spaces_requests():
    async def run():
        lim = RateLimiter(20.0)
        t = time.monotonic()
        await asyncio.gather(*(lim.wait() for _ in range(6)))
        return time.monotonic() - t

    assert asyncio.run(run()) >= 0.24
