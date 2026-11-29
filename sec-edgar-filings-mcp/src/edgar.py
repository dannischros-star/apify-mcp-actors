"""Pure parsers for SEC EDGAR Form D XML, submissions JSON, and XBRL companyfacts."""
from __future__ import annotations

from typing import Any
import xml.etree.ElementTree as ET


def _txt(root: ET.Element | None, path: str) -> str | None:
    if root is None:
        return None
    el = root.find(path)
    if el is not None and el.text and el.text.strip():
        return el.text.strip()
    return None


def _num(raw: str | None) -> float | None:
    if not raw:
        return None
    cleaned = raw.strip().replace(",", "")
    if cleaned.lower() in ("indefinite", "none", "n/a", ""):
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


def parse_form_d_xml(xml_text: str) -> dict[str, Any]:
    """Parse official SEC Form D primary_doc.xml into structured startup funding fields."""
    root = ET.fromstring(xml_text)
    issuer = root.find("primaryIssuer")
    addr = issuer.find("issuerAddress") if issuer is not None else None
    offering = root.find("offeringData")
    amounts = offering.find("offeringSalesAmounts") if offering is not None else None
    investors = offering.find("investors") if offering is not None else None
    ind_group = offering.find("industryGroup") if offering is not None else None
    amend = offering.find("typeOfFiling/newOrAmendment") if offering is not None else None
    first_sale = offering.find("typeOfFiling/dateOfFirstSale") if offering is not None else None

    city = _txt(addr, "city")
    state = _txt(addr, "stateOrCountry")
    location = ", ".join(p for p in (city, state) if p) or None

    executives: list[str] = []
    rel_list = root.find("relatedPersonsList")
    if rel_list is not None:
        for person in rel_list.findall("relatedPersonInfo"):
            fn = _txt(person, "relatedPersonName/firstName") or ""
            ln = _txt(person, "relatedPersonName/lastName") or ""
            full = f"{fn} {ln}".strip()
            roles = [
                el.text.strip()
                for el in person.findall("relatedPersonRelationshipList/relationship")
                if el.text and el.text.strip()
            ]
            if full:
                executives.append(f"{full} ({', '.join(roles)})" if roles else full)

    exemptions = [
        el.text.strip()
        for el in (offering.findall("federalExemptionsExclusions/item") if offering is not None else [])
        if el.text and el.text.strip()
    ]

    return {
        "entityName": _txt(issuer, "entityName"),
        "cik": _txt(issuer, "cik"),
        "entityType": _txt(issuer, "entityType"),
        "yearOfInc": _txt(issuer, "yearOfInc/value"),
        "jurisdiction": _txt(issuer, "jurisdictionOfInc"),
        "location": location,
        "phone": _txt(issuer, "issuerPhoneNumber"),
        "industryGroup": _txt(ind_group, "industryGroupType"),
        "revenueRange": _txt(offering, "issuerSize/revenueRange"),
        "isAmendment": (_txt(amend, "isAmendment") or "").lower() == "true",
        "dateOfFirstSale": _txt(first_sale, "value"),
        "exemptions": exemptions,
        "minimumInvestmentUsd": _num(_txt(offering, "minimumInvestmentAccepted")),
        "totalOfferingAmountUsd": _num(_txt(amounts, "totalOfferingAmount")),
        "totalAmountSoldUsd": _num(_txt(amounts, "totalAmountSold")),
        "totalRemainingUsd": _num(_txt(amounts, "totalRemaining")),
        "isIndefiniteOffering": (_txt(amounts, "totalOfferingAmount") or "").lower() == "indefinite",
        "totalInvestorsCount": int(_num(_txt(investors, "totalNumberAlreadyInvested")) or 0) or None,
        "executives": executives[:10],
    }


def extract_xbrl_financials(
    facts_json: dict[str, Any],
    *,
    cik: str,
    fiscal_period: str = "annual",
    max_results: int = 12,
) -> list[dict[str, Any]]:
    """Aggregate core GAAP financial statements from SEC companyfacts XBRL JSON."""
    entity = facts_json.get("entityName") or cik
    us_gaap = (facts_json.get("facts") or {}).get("us-gaap") or {}

    metric_tags = {
        "revenueUsd": [
            "RevenueFromContractWithCustomerExcludingAssessedTax",
            "Revenues",
            "SalesRevenueNet",
        ],
        "netIncomeUsd": ["NetIncomeLoss"],
        "epsDilutedUsd": ["EarningsPerShareDiluted"],
        "operatingCashFlowUsd": ["NetCashProvidedByUsedInOperatingActivities"],
        "assetsUsd": ["Assets"],
        "liabilitiesUsd": ["Liabilities"],
        "cashAndEquivalentsUsd": ["CashAndCashEquivalentsAtCarryingValue"],
        "stockholdersEquityUsd": ["StockholdersEquity"],
    }

    allowed_forms = {"10-K", "20-F"} if fiscal_period == "annual" else ({"10-Q"} if fiscal_period == "quarterly" else {"10-K", "10-Q", "20-F"})
    by_period: dict[tuple[str, str], dict[str, Any]] = {}

    for field_name, tags in metric_tags.items():
        for tag in tags:
            tag_obj = us_gaap.get(tag)
            if not tag_obj:
                continue
            units = tag_obj.get("units") or {}
            unit_key = "USD/shares" if field_name == "epsDilutedUsd" else "USD"
            entries = units.get(unit_key) or (next(iter(units.values())) if units else [])
            for item in entries:
                form = item.get("form")
                if form not in allowed_forms:
                    continue
                end_date = item.get("end")
                fp = item.get("fp") or ""
                fy = item.get("fy")
                if not end_date:
                    continue
                if fiscal_period == "annual" and fp not in ("FY", ""):
                    continue
                key = (end_date, form)
                rec = by_period.setdefault(key, {
                    "mode": "company_financials",
                    "entityName": entity,
                    "cik": cik,
                    "form": form,
                    "fiscalYear": fy,
                    "fiscalPeriod": fp,
                    "periodEnd": end_date,
                    "filingDate": item.get("filed"),
                    "filingUrl": f"https://www.sec.gov/edgar/browse/?CIK={cik}",
                })
                # Prefer first (most canonical) tag if already populated for this period
                if field_name not in rec:
                    rec[field_name] = item.get("val")
                if item.get("filed") and (not rec.get("filingDate") or item["filed"] > rec["filingDate"]):
                    rec["filingDate"] = item["filed"]

    rows = sorted(by_period.values(), key=lambda x: (x["periodEnd"], x.get("filingDate") or ""), reverse=True)
    return rows[:max_results]
