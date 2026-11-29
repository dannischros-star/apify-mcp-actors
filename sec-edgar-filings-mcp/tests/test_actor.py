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
