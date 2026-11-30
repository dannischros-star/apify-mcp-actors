"""Pure parsers for SEC EDGAR Form D XML, submissions JSON, and XBRL companyfacts."""
from __future__ import annotations

import re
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
            parts = [
                _txt(person, "relatedPersonName/firstName") or "",
                _txt(person, "relatedPersonName/middleName") or "",
                _txt(person, "relatedPersonName/lastName") or "",
            ]
            full = " ".join(p for p in parts if p and p.strip().lower() not in ("(none)", "none", "n/a", "-")).strip()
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


ITEMS_8K = {
    "1.01": "Entry into a material definitive agreement",
    "1.02": "Termination of a material definitive agreement",
    "1.03": "Bankruptcy or receivership",
    "1.05": "Material cybersecurity incident",
    "2.01": "Completion of acquisition or disposition of assets",
    "2.02": "Results of operations and financial condition",
    "2.03": "Creation of a direct financial obligation",
    "2.05": "Costs associated with exit or disposal activities",
    "2.06": "Material impairments",
    "3.01": "Delisting or failure to satisfy listing rule",
    "3.02": "Unregistered sales of equity securities",
    "4.01": "Change in certifying accountant",
    "4.02": "Non-reliance on previously issued financial statements",
    "5.01": "Change in control",
    "5.02": "Departure or appointment of directors or officers",
    "5.03": "Amendments to articles or bylaws",
    "5.07": "Shareholder vote results",
    "7.01": "Regulation FD disclosure",
    "8.01": "Other events",
    "9.01": "Financial statements and exhibits",
}

FORM4_CODES = {
    "P": "Open-market purchase",
    "S": "Open-market sale",
    "A": "Grant or award",
    "D": "Disposition to issuer",
    "F": "Tax withholding (shares withheld)",
    "I": "Discretionary transaction",
    "M": "Option exercise / conversion",
    "C": "Conversion of derivative",
    "E": "Expiration of short derivative",
    "H": "Expiration of long derivative",
    "O": "Exercise of out-of-the-money derivative",
    "X": "Exercise of in-the-money derivative",
    "G": "Gift",
    "L": "Small acquisition",
    "W": "Acquisition or disposition by will",
    "Z": "Deposit into or withdrawal from voting trust",
    "J": "Other acquisition or disposition",
    "K": "Equity swap or similar",
    "U": "Disposition due to tender of shares",
    "V": "Transaction voluntarily reported earlier",
}


def _val(el: ET.Element | None, path: str) -> str | None:
    """Form 4 wraps most values in <value>; accept both wrapped and bare elements."""
    if el is None:
        return None
    node = el.find(path + "/value")
    if node is None:
        node = el.find(path)
    if node is not None and node.text and node.text.strip():
        return node.text.strip()
    return None


def _bool(raw: str | None) -> bool:
    return str(raw or "").strip().lower() in ("1", "true", "yes")


def parse_form4_xml(xml_text: str) -> dict[str, Any]:
    """Parse an SEC Form 4/4A ownershipDocument into issuer, owners and normalized transactions."""
    root = ET.fromstring(xml_text)
    issuer = root.find("issuer")
    owners = []
    for ro in root.findall("reportingOwner"):
        rel = ro.find("reportingOwnerRelationship")
        owners.append({
            "name": _txt(ro, "reportingOwnerId/rptOwnerName"),
            "cik": _txt(ro, "reportingOwnerId/rptOwnerCik"),
            "isDirector": _bool(_txt(rel, "isDirector")),
            "isOfficer": _bool(_txt(rel, "isOfficer")),
            "isTenPercentOwner": _bool(_txt(rel, "isTenPercentOwner")),
            "officerTitle": _txt(rel, "officerTitle"),
        })
    plan = _bool(_txt(root, "aff10b5One"))
    txs: list[dict[str, Any]] = []
    for table, is_deriv in (("nonDerivativeTable/nonDerivativeTransaction", False),
                            ("derivativeTable/derivativeTransaction", True)):
        for t in root.findall(table):
            code = _txt(t, "transactionCoding/transactionCode")
            shares = _num(_val(t, "transactionAmounts/transactionShares"))
            price = _num(_val(t, "transactionAmounts/transactionPricePerShare"))
            txs.append({
                "securityTitle": _val(t, "securityTitle"),
                "isDerivative": is_deriv,
                "transactionDate": _val(t, "transactionDate"),
                "transactionCode": code,
                "transactionCodeLabel": FORM4_CODES.get(code or "", code),
                "acquiredDisposed": _val(t, "transactionAmounts/transactionAcquiredDisposedCode"),
                "shares": shares,
                "pricePerShareUsd": price,
                "valueUsd": round(shares * price, 2) if shares is not None and price is not None else None,
                "sharesOwnedAfter": _num(_val(t, "postTransactionAmounts/sharesOwnedFollowingTransaction")),
                "directOrIndirect": _val(t, "ownershipNature/directOrIndirectOwnership"),
                "exercisePriceUsd": _num(_val(t, "conversionOrExercisePrice")) if is_deriv else None,
            })
    return {
        "documentType": _txt(root, "documentType"),
        "periodOfReport": _txt(root, "periodOfReport"),
        "issuerCik": _txt(issuer, "issuerCik"),
        "issuerName": _txt(issuer, "issuerName"),
        "issuerTicker": _txt(issuer, "issuerTradingSymbol"),
        "isRule10b5_1Plan": plan,
        "owners": owners,
        "transactions": txs,
    }


def form4_rows(parsed: dict[str, Any], *, filing: dict[str, Any], codes: set[str] | None, min_value: float,
               include_derivative: bool) -> list[dict[str, Any]]:
    """Flatten one parsed Form 4 into charged output rows (one per matching transaction)."""
    owners = parsed.get("owners") or []
    owner = owners[0] if owners else {}
    roles = []
    if owner.get("isDirector"):
        roles.append("Director")
    if owner.get("isOfficer"):
        roles.append(owner.get("officerTitle") or "Officer")
    if owner.get("isTenPercentOwner"):
        roles.append("10% Owner")
    rows = []
    for t in parsed.get("transactions") or []:
        if t["isDerivative"] and not include_derivative:
            continue
        if codes and (t.get("transactionCode") or "") not in codes:
            continue
        if min_value > 0 and (t.get("valueUsd") or 0) < min_value:
            continue
        rows.append({
            "mode": "insider_trades",
            "issuerName": parsed.get("issuerName"),
            "issuerTicker": parsed.get("issuerTicker"),
            "issuerCik": parsed.get("issuerCik"),
            "insiderName": owner.get("name"),
            "insiderCik": owner.get("cik"),
            "insiderRoles": roles,
            "otherReportingOwners": [o.get("name") for o in owners[1:]],
            "isRule10b5_1Plan": parsed.get("isRule10b5_1Plan"),
            **t,
            "form": parsed.get("documentType") or filing.get("form"),
            "filingDate": filing.get("filingDate"),
            "accessionNumber": filing.get("accessionNumber"),
            "filingUrl": filing.get("filingUrl"),
        })
    return rows


_FLOW_METRICS: dict[str, tuple[str, list[str]]] = {
    "revenueUsd": ("USD", ["RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues", "SalesRevenueNet",
                           "RevenueFromContractWithCustomerIncludingAssessedTax"]),
    "grossProfitUsd": ("USD", ["GrossProfit"]),
    "operatingIncomeUsd": ("USD", ["OperatingIncomeLoss"]),
    "netIncomeUsd": ("USD", ["NetIncomeLoss", "ProfitLoss"]),
    "epsDilutedUsd": ("USD/shares", ["EarningsPerShareDiluted"]),
    "epsBasicUsd": ("USD/shares", ["EarningsPerShareBasic"]),
    "rndExpenseUsd": ("USD", ["ResearchAndDevelopmentExpense"]),
    "operatingCashFlowUsd": ("USD", ["NetCashProvidedByUsedInOperatingActivities",
                                     "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations"]),
    "capexUsd": ("USD", ["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets",
                         "PaymentsToAcquirePropertyPlantAndEquipmentAndIntangibleAssets"]),
}
_INSTANT_METRICS: dict[str, list[str]] = {
    "assetsUsd": ["Assets"],
    "liabilitiesUsd": ["Liabilities"],
    "cashAndEquivalentsUsd": ["CashAndCashEquivalentsAtCarryingValue"],
    "stockholdersEquityUsd": ["StockholdersEquity"],
    "longTermDebtUsd": ["LongTermDebtNoncurrent", "LongTermDebt"],
}


def _framed(entries: list[dict[str, Any]], pattern: str) -> dict[str, dict[str, Any]]:
    rx = re.compile(pattern)
    return {e["frame"]: e for e in entries if isinstance(e, dict) and rx.match(str(e.get("frame") or ""))}


def _pct(num: Any, den: Any) -> float | None:
    if isinstance(num, (int, float)) and isinstance(den, (int, float)) and den:
        return round(100.0 * num / den, 2)
    return None


def _growth(cur: Any, prev: Any) -> float | None:
    if isinstance(cur, (int, float)) and isinstance(prev, (int, float)) and prev:
        return round(100.0 * (cur - prev) / abs(prev), 2)
    return None


def extract_xbrl_financials(
    facts_json: dict[str, Any],
    *,
    cik: str,
    fiscal_period: str = "annual",
    max_results: int = 12,
) -> list[dict[str, Any]]:
    """Build clean annual / quarterly statements from SEC companyfacts using SEC's calendar `frame` keys.

    Frames (CY2024 for annual durations, CY2024Q3 for 3-month quarters, CY2024Q3I for balance-sheet instants)
    are SEC's own de-duplication of restated and comparative facts, so a 6-month or 9-month year-to-date value
    can never be mixed into a quarterly row.
    """
    entity = facts_json.get("entityName") or cik
    us_gaap = (facts_json.get("facts") or {}).get("us-gaap") or {}
    modes = {"annual": [r"^CY\d{4}$"], "quarterly": [r"^CY\d{4}Q[1-4]$"], "all": [r"^CY\d{4}$", r"^CY\d{4}Q[1-4]$"]}
    patterns = modes.get(fiscal_period, modes["annual"])

    def entries(tag: str, unit: str) -> list[dict[str, Any]]:
        return ((us_gaap.get(tag) or {}).get("units") or {}).get(unit) or []

    periods: dict[str, dict[str, Any]] = {}
    for pattern in patterns:
        for field, (unit, tags) in _FLOW_METRICS.items():
            for tag in tags:
                for frame, e in _framed(entries(tag, unit), pattern).items():
                    row = periods.setdefault(frame, {
                        "mode": "company_financials",
                        "entityName": entity,
                        "cik": cik,
                        "calendarFrame": frame,
                        "periodType": "annual" if "Q" not in frame else "quarterly",
                        "periodStart": e.get("start"),
                        "periodEnd": e.get("end"),
                        "fiscalYear": e.get("fy"),
                        "fiscalPeriod": e.get("fp"),
                        "form": e.get("form"),
                        "filingDate": e.get("filed"),
                        "accessionNumber": e.get("accn"),
                    })
                    row.setdefault(field, e.get("val"))
    instants: dict[str, dict[str, Any]] = {}
    for field, tags in _INSTANT_METRICS.items():
        for tag in tags:
            for e in entries(tag, "USD"):
                if not isinstance(e, dict) or not e.get("end"):
                    continue
                cur = instants.setdefault(e["end"], {})
                if field not in cur or (e.get("filed") or "") > (cur[field][1] or ""):
                    if field not in cur or cur[field][2] == tag or tags.index(tag) <= tags.index(cur[field][2]):
                        cur[field] = (e.get("val"), e.get("filed"), tag)
    for row in periods.values():
        for field, (val, _filed, _tag) in (instants.get(row.get("periodEnd") or "") or {}).items():
            row[field] = val
        ocf, capex = row.get("operatingCashFlowUsd"), row.get("capexUsd")
        if isinstance(ocf, (int, float)) and isinstance(capex, (int, float)):
            row["freeCashFlowUsd"] = ocf - capex
        rev = row.get("revenueUsd")
        row["grossMarginPct"] = _pct(row.get("grossProfitUsd"), rev)
        row["operatingMarginPct"] = _pct(row.get("operatingIncomeUsd"), rev)
        row["netMarginPct"] = _pct(row.get("netIncomeUsd"), rev)
    for frame, row in periods.items():
        m = re.match(r"^CY(\d{4})(Q[1-4])?$", frame)
        if not m:
            continue
        prev = periods.get(f"CY{int(m.group(1)) - 1}{m.group(2) or ''}")
        row["revenueYoYPct"] = _growth(row.get("revenueUsd"), (prev or {}).get("revenueUsd"))
        row["netIncomeYoYPct"] = _growth(row.get("netIncomeUsd"), (prev or {}).get("netIncomeUsd"))
        row["epsDilutedYoYPct"] = _growth(row.get("epsDilutedUsd"), (prev or {}).get("epsDilutedUsd"))
    rows = [r for r in periods.values() if r.get("revenueUsd") is not None or r.get("netIncomeUsd") is not None]
    rows.sort(key=lambda r: (r.get("periodEnd") or "", r.get("periodType") == "annual"), reverse=True)
    for r in rows:
        r["filingUrl"] = f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={cik}&type=10-&dateb=&owner=include&count=40"
    return rows[:max_results]
