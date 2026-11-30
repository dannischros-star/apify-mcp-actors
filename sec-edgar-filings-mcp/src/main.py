"""Apify Actor: SEC EDGAR API - Form D funding rounds, Form 4 insider trades, filings, full-text search, XBRL.

v1.1: shared token-bucket rate limiter with concurrent document fetching (SEC fair-access compliant), Form D
noise filters (pooled investment funds, industries), a new insider_trades mode (per company or market-wide),
and frame-based XBRL statements with margins and YoY growth.
"""
from __future__ import annotations

import asyncio
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlencode

import httpx
from apify import Actor

from .edgar import ITEMS_8K, extract_xbrl_financials, form4_rows, parse_form4_xml, parse_form_d_xml

DEFAULT_UA_EMAIL = "sec-edgar-mcp@apify-actor.org"
# Real-estate and investment vehicles that crowd Form D feeds but are not operating companies raising a round.
DEFAULT_EXCLUDED_GROUPS = ["Investing", "Other Real Estate", "REITS and Finance", "Residential", "Commercial"]
MAX_RPS = 8.0  # SEC fair-access limit is 10 requests/second per IP; stay below it.


class RateLimiter:
    """Async token bucket shared by every request of the run."""

    def __init__(self, rate: float) -> None:
        self.interval = 1.0 / rate
        self._next = 0.0
        self._lock = asyncio.Lock()

    async def wait(self) -> None:
        async with self._lock:
            now = time.monotonic()
            if self._next > now:
                await asyncio.sleep(self._next - now)
                now = time.monotonic()
            self._next = max(now, self._next) + self.interval


class Sec:
    def __init__(self, client: httpx.AsyncClient, limiter: RateLimiter) -> None:
        self.client = client
        self.limiter = limiter
        self.requests = 0
        self.blocked = 0

    async def get(self, url: str, retries: int = 4) -> httpx.Response | None:
        for attempt in range(retries):
            await self.limiter.wait()
            self.requests += 1
            try:
                r = await self.client.get(url, follow_redirects=True)
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                Actor.log.warning(f"SEC transport error ({type(exc).__name__}) on {url} (attempt {attempt + 1}/{retries})")
                await asyncio.sleep(1.0 * (attempt + 1))
                continue
            if r.status_code == 200:
                return r
            if r.status_code in (403, 429, 500, 502, 503, 504):
                if r.status_code in (403, 429):
                    self.blocked += 1
                await asyncio.sleep(1.5 * (attempt + 1))
                continue
            if r.status_code != 404:
                Actor.log.warning(f"SEC HTTP {r.status_code} for {url}")
            return None
        return None


async def resolve_cik(sec: Sec, ticker_or_cik: str) -> tuple[str | None, str | None]:
    raw = (ticker_or_cik or "").strip()
    if not raw:
        return None, None
    if raw.isdigit():
        return raw.zfill(10), None
    r = await sec.get("https://www.sec.gov/files/company_tickers.json")
    if not r:
        return None, None
    target = raw.upper().replace(".", "-")
    for entry in r.json().values():
        if str(entry.get("ticker", "")).upper() == target:
            return str(entry["cik_str"]).zfill(10), entry.get("title")
    return None, None


def _date_bounds(inp: dict[str, Any]) -> tuple[str, str]:
    now = datetime.now(timezone.utc).date()
    end_dt = (inp.get("endDate") or "").strip() or now.isoformat()
    start_dt = (inp.get("startDate") or "").strip()
    if not start_dt:
        days = max(1, min(3650, int(inp.get("lookbackDays") or 30)))
        start_dt = (now - timedelta(days=days)).isoformat()
    return start_dt, end_dt


async def efts_hits(sec: Sec, *, query: str, forms: list[str], start_dt: str, end_dt: str, max_hits: int) -> list[dict]:
    """Page through EDGAR full-text search (100 hits per page) and return raw hits, newest first."""
    hits: list[dict] = []
    seen: set[str] = set()
    page_from = 0
    while len(hits) < max_hits and page_from < 10000:
        params: dict[str, Any] = {"dateRange": "custom", "startdt": start_dt, "enddt": end_dt, "from": page_from}
        if query:
            params["q"] = f'"{query}"' if " " not in query and not query.startswith('"') else query
        if forms:
            params["forms"] = ",".join(forms)
        r = await sec.get(f"https://efts.sec.gov/LATEST/search-index?{urlencode(params)}")
        if not r:
            break
        page = (r.json().get("hits") or {}).get("hits") or []
        if not page:
            break
        for h in page:
            key = h.get("_id") or ""
            if key in seen:
                continue
            seen.add(key)
            hits.append(h)
        if len(page) < 100:
            break
        page_from += len(page)
    hits.sort(key=lambda h: ((h.get("_source") or {}).get("file_date") or ""), reverse=True)
    return hits[:max_hits]


def hit_meta(h: dict) -> dict[str, Any]:
    src = h.get("_source") or {}
    adsh = src.get("adsh") or ""
    ciks = [str(c) for c in (src.get("ciks") or [])]
    doc = (h.get("_id") or "").split(":", 1)[1] if ":" in (h.get("_id") or "") else ""
    names = src.get("display_names") or []
    locs = src.get("biz_locations") or []
    cik10 = ciks[0].zfill(10) if ciks else ""
    return {
        "adsh": adsh,
        "adshNoDash": adsh.replace("-", ""),
        "ciks": ciks,
        "doc": doc,
        "entityName": re.sub(r"\s*\(CIK \d+\)\s*$", "", names[0]) if names else cik10,
        "cik": cik10,
        "form": src.get("form"),
        "filingDate": src.get("file_date"),
        "location": locs[0] if locs else None,
    }


async def run_form_d(sec: Sec, inp: dict[str, Any], *, query: str, start_dt: str, end_dt: str, max_results: int) -> int:
    forms = [str(f).strip() for f in (inp.get("forms") or []) if str(f).strip()] or ["D"]
    min_usd = max(0.0, float(inp.get("minOfferingUsd") or 0))
    exclude_funds = bool(inp.get("excludePooledFunds", True))
    industries = {str(x).strip().lower() for x in (inp.get("industryGroups") or []) if str(x).strip()}
    raw_excl = inp.get("excludeIndustryGroups")
    excluded = {str(x).strip().lower() for x in (DEFAULT_EXCLUDED_GROUPS if raw_excl is None else raw_excl) if str(x).strip()}
    parse_xml = bool(inp.get("parseFormDXml", True))
    selective = min_usd > 0 or exclude_funds or bool(industries) or bool(excluded)
    scan_cap = max(max_results * 2, 400 if selective else 100)
    sem = asyncio.Semaphore(6)

    async def build(h: dict) -> dict[str, Any] | None:
        m = hit_meta(h)
        cik_int = str(int(m["cik"])) if m["cik"].isdigit() else ""
        rec: dict[str, Any] = {
            "mode": "form_d_funding",
            "entityName": m["entityName"],
            "cik": m["cik"],
            "form": m["form"],
            "filingDate": m["filingDate"],
            "accessionNumber": m["adsh"],
            "location": m["location"],
            "industryGroup": None,
            "totalOfferingAmountUsd": None,
            "totalAmountSoldUsd": None,
            "executives": [],
            "filingUrl": (f"https://www.sec.gov/Archives/edgar/data/{cik_int}/{m['adshNoDash']}/{m['doc']}"
                          if cik_int and m["doc"] else f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={m['cik']}"),
            "secCompanyUrl": f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={m['cik']}",
        }
        if parse_xml and cik_int:
            async with sem:
                xml_url = f"https://www.sec.gov/Archives/edgar/data/{cik_int}/{m['adshNoDash']}/primary_doc.xml"
                rx = await sec.get(xml_url)
            if rx is not None:
                try:
                    parsed = parse_form_d_xml(rx.text)
                    rec.update({k: v for k, v in parsed.items() if v is not None or k not in rec})
                    rec["xmlUrl"] = xml_url
                except Exception as exc:  # noqa: BLE001
                    Actor.log.debug(f"Form D XML parse failed {xml_url}: {exc}")
        group = str(rec.get("industryGroup") or "").lower()
        rec["isPooledInvestmentFund"] = "pooled investment fund" in group
        rec["isNewRound"] = not rec.get("isAmendment", False)
        if exclude_funds and rec["isPooledInvestmentFund"]:
            return None
        if industries and group not in industries:
            return None
        if excluded and group in excluded:
            return None
        if min_usd > 0 and max(rec.get("totalOfferingAmountUsd") or 0.0, rec.get("totalAmountSoldUsd") or 0.0) < min_usd:
            return None
        return rec

    # Stream EFTS pages (100 hits each, newest first) and stop as soon as enough rounds pass the filters.
    pushed = scanned = 0
    page_from = 0
    seen: set[str] = set()
    while pushed < max_results and scanned < scan_cap:
        params: dict[str, Any] = {"dateRange": "custom", "startdt": start_dt, "enddt": end_dt, "from": page_from,
                                  "forms": ",".join(forms)}
        if query:
            params["q"] = f'"{query}"' if " " not in query and not query.startswith('"') else query
        r = await sec.get(f"https://efts.sec.gov/LATEST/search-index?{urlencode(params)}")
        page = ((r.json().get("hits") or {}).get("hits") or []) if r else []
        if not page:
            break
        fresh = [h for h in page if (h.get("_id") or "") not in seen]
        seen.update(h.get("_id") or "" for h in page)
        for i in range(0, len(fresh), 24):
            if pushed >= max_results or scanned >= scan_cap:
                break
            chunk = fresh[i:i + 24]
            scanned += len(chunk)
            batch = [x for x in await asyncio.gather(*(build(h) for h in chunk)) if x][: max_results - pushed]
            if batch:
                res = await Actor.push_data(batch, charged_event_name="sec-record")
                pushed += len(batch)
                if res is not None and getattr(res, "event_charge_limit_reached", False):
                    Actor.log.warning("Maximum cost per run reached; stopping cleanly.")
                    return pushed
        if len(page) < 100:
            break
        page_from += len(page)
    Actor.log.info(f"Form D: scanned {scanned} filings, {pushed} passed the filters")
    return pushed


async def run_insider_trades(sec: Sec, inp: dict[str, Any], *, start_dt: str, end_dt: str, max_results: int) -> int:
    codes = {str(c).strip().upper() for c in (inp.get("transactionCodes") or ["P", "S"]) if str(c).strip()}
    min_value = max(0.0, float(inp.get("minTransactionValueUsd") or 0))
    include_deriv = bool(inp.get("includeDerivative", False))
    max_filings = max(1, min(1000, int(inp.get("maxFilingsToScan") or 150)))
    ticker = str(inp.get("tickerOrCik") or "").strip()
    filings: list[dict[str, Any]] = []
    if ticker:
        cik10, _title = await resolve_cik(sec, ticker)
        if not cik10:
            await Actor.fail(status_message=f"Could not resolve ticker or CIK '{ticker}' in SEC EDGAR.")
            return 0
        r = await sec.get(f"https://data.sec.gov/submissions/CIK{cik10}.json")
        if not r:
            await Actor.fail(status_message=f"Failed to fetch SEC submissions for CIK {cik10}.")
            return 0
        recent = (r.json().get("filings") or {}).get("recent") or {}
        cik_int = str(int(cik10))
        for i, form in enumerate(recent.get("form") or []):
            if form not in ("4", "4/A"):
                continue
            fdate = (recent.get("filingDate") or [""])[i]
            if fdate < start_dt or fdate > end_dt:
                continue
            acc = (recent.get("accessionNumber") or [""])[i]
            doc = re.sub(r"^xsl[^/]*/", "", (recent.get("primaryDocument") or [""])[i])
            filings.append({"form": form, "filingDate": fdate, "accessionNumber": acc,
                            "xmlUrls": [f"https://www.sec.gov/Archives/edgar/data/{cik_int}/{acc.replace('-', '')}/{doc}"],
                            "filingUrl": f"https://www.sec.gov/Archives/edgar/data/{cik_int}/{acc.replace('-', '')}/{acc}-index.htm"})
            if len(filings) >= max_filings:
                break
    else:
        hits = await efts_hits(sec, query="", forms=["4"], start_dt=start_dt, end_dt=end_dt, max_hits=max_filings)
        for h in hits:
            m = hit_meta(h)
            urls = [f"https://www.sec.gov/Archives/edgar/data/{int(c)}/{m['adshNoDash']}/{m['doc']}" for c in m["ciks"] if c.isdigit()]
            filings.append({"form": m["form"], "filingDate": m["filingDate"], "accessionNumber": m["adsh"], "xmlUrls": urls,
                            "filingUrl": urls[0] if urls else None})
    sem = asyncio.Semaphore(6)

    async def rows_for(f: dict[str, Any]) -> list[dict[str, Any]]:
        async with sem:
            for url in f["xmlUrls"]:
                rx = await sec.get(url, retries=2)
                if rx is None:
                    continue
                try:
                    parsed = parse_form4_xml(rx.text)
                except Exception:  # noqa: BLE001
                    return []
                return form4_rows(parsed, filing=f, codes=codes or None, min_value=min_value, include_derivative=include_deriv)
        return []

    pushed = 0
    for i in range(0, len(filings), 30):
        if pushed >= max_results:
            break
        chunk = await asyncio.gather(*(rows_for(f) for f in filings[i:i + 30]))
        batch = [r for rows in chunk for r in rows][: max_results - pushed]
        if batch:
            res = await Actor.push_data(batch, charged_event_name="sec-record")
            pushed += len(batch)
            if res is not None and getattr(res, "event_charge_limit_reached", False):
                Actor.log.warning("Maximum cost per run reached; stopping cleanly.")
                break
    return pushed


async def run_fulltext(sec: Sec, inp: dict[str, Any], *, query: str, start_dt: str, end_dt: str, max_results: int) -> int:
    forms = [str(f).strip() for f in (inp.get("forms") or []) if str(f).strip()]
    hits = await efts_hits(sec, query=query or "artificial intelligence", forms=forms, start_dt=start_dt,
                           end_dt=end_dt, max_hits=max_results)
    rows = []
    for h in hits:
        m = hit_meta(h)
        cik_int = str(int(m["cik"])) if m["cik"].isdigit() else ""
        rows.append({
            "mode": "fulltext_search", "entityName": m["entityName"], "cik": m["cik"], "form": m["form"],
            "filingDate": m["filingDate"], "accessionNumber": m["adsh"], "location": m["location"],
            "description": ((h.get("_source") or {}).get("file_description")),
            "filingUrl": (f"https://www.sec.gov/Archives/edgar/data/{cik_int}/{m['adshNoDash']}/{m['doc']}"
                          if cik_int and m["doc"] else None),
        })
    if rows:
        await Actor.push_data(rows, charged_event_name="sec-record")
    return len(rows)


async def run_company_filings(sec: Sec, *, ticker_or_cik: str, forms: list[str], start_dt: str | None, max_results: int) -> int:
    cik10, title = await resolve_cik(sec, ticker_or_cik)
    if not cik10:
        await Actor.fail(status_message=f"Could not resolve ticker or CIK '{ticker_or_cik}' in SEC EDGAR.")
        return 0
    r = await sec.get(f"https://data.sec.gov/submissions/CIK{cik10}.json")
    if not r:
        await Actor.fail(status_message=f"Failed to fetch SEC submissions for CIK {cik10}.")
        return 0
    data = r.json()
    entity = data.get("name") or title or cik10
    recent = (data.get("filings") or {}).get("recent") or {}
    allowed = {f.upper() for f in (forms or ["10-K", "10-Q", "8-K"])}
    cik_int = str(int(cik10))
    batch: list[dict[str, Any]] = []
    for i, form in enumerate(recent.get("form") or []):
        if len(batch) >= max_results:
            break
        if allowed and str(form).upper() not in allowed:
            continue
        fdate = (recent.get("filingDate") or [""])[i]
        if start_dt and fdate and fdate < start_dt:
            continue
        acc = (recent.get("accessionNumber") or [""])[i]
        doc = (recent.get("primaryDocument") or [""])[i]
        items = (recent.get("items") or [""] * (i + 1))[i] if recent.get("items") else ""
        batch.append({
            "mode": "company_filings",
            "entityName": entity,
            "ticker": ticker_or_cik.upper() if not ticker_or_cik.isdigit() else None,
            "cik": cik10,
            "form": form,
            "filingDate": fdate,
            "reportDate": (recent.get("reportDate") or [""])[i] or None,
            "accessionNumber": acc,
            "description": (recent.get("primaryDocDescription") or [""])[i] or None,
            "items8K": [x.strip() for x in str(items).split(",") if x.strip()] if form.startswith("8-K") else [],
            "items8KLabels": [ITEMS_8K.get(x.strip(), x.strip()) for x in str(items).split(",") if x.strip()] if form.startswith("8-K") else [],
            "sicDescription": data.get("sicDescription"),
            "stateOfIncorporation": data.get("stateOfIncorporation"),
            "filingUrl": f"https://www.sec.gov/Archives/edgar/data/{cik_int}/{acc.replace('-', '')}/{doc}" if acc and doc else None,
        })
    if batch:
        await Actor.push_data(batch, charged_event_name="sec-record")
    return len(batch)


async def run_company_financials(sec: Sec, *, ticker_or_cik: str, fiscal_period: str, max_results: int) -> int:
    cik10, _ = await resolve_cik(sec, ticker_or_cik)
    if not cik10:
        await Actor.fail(status_message=f"Could not resolve ticker or CIK '{ticker_or_cik}' in SEC EDGAR.")
        return 0
    r = await sec.get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik10}.json")
    if not r:
        await Actor.fail(status_message=f"Failed to fetch SEC XBRL companyfacts for CIK {cik10}.")
        return 0
    rows = extract_xbrl_financials(r.json(), cik=cik10, fiscal_period=fiscal_period, max_results=max_results)
    for row in rows:
        row["ticker"] = ticker_or_cik.upper() if not ticker_or_cik.isdigit() else None
    if rows:
        await Actor.push_data(rows, charged_event_name="sec-record")
    return len(rows)


async def main() -> None:
    async with Actor:
        t0 = time.monotonic()
        inp: dict[str, Any] = await Actor.get_input() or {}
        mode = str(inp.get("mode") or "form_d_funding").strip()
        max_results = max(1, min(500, int(inp.get("maxResults") or 10)))
        query = (inp.get("query") or "").strip()
        start_dt, end_dt = _date_bounds(inp)
        email = str(inp.get("contactEmail") or "").strip() or DEFAULT_UA_EMAIL
        headers = {
            # SEC requires a declared User-Agent with contact details for automated access.
            "User-Agent": f"ApifySecEdgarMcp/1.1 {email}",
            "Accept": "application/json, application/xml, text/xml, */*",
            "Accept-Encoding": "gzip, deflate",
        }
        async with httpx.AsyncClient(headers=headers, timeout=httpx.Timeout(30.0, connect=15.0)) as client:
            sec = Sec(client, RateLimiter(MAX_RPS))
            if mode == "form_d_funding":
                pushed = await run_form_d(sec, inp, query=query, start_dt=start_dt, end_dt=end_dt, max_results=max_results)
            elif mode == "insider_trades":
                pushed = await run_insider_trades(sec, inp, start_dt=start_dt, end_dt=end_dt, max_results=max_results)
            elif mode == "fulltext_search":
                pushed = await run_fulltext(sec, inp, query=query, start_dt=start_dt, end_dt=end_dt, max_results=max_results)
            elif mode == "company_filings":
                pushed = await run_company_filings(
                    sec, ticker_or_cik=str(inp.get("tickerOrCik") or "AAPL"),
                    forms=[str(f).strip() for f in (inp.get("forms") or []) if str(f).strip()],
                    start_dt=(inp.get("startDate") or "").strip() or None, max_results=max_results)
            elif mode == "company_financials":
                pushed = await run_company_financials(
                    sec, ticker_or_cik=str(inp.get("tickerOrCik") or "AAPL"),
                    fiscal_period=str(inp.get("fiscalPeriod") or "annual"), max_results=max_results)
            else:
                await Actor.fail(status_message=f"Unsupported mode: {mode}")
                return
        summary = {
            "mode": mode, "recordsPushed": pushed, "startDate": start_dt, "endDate": end_dt,
            "secRequests": sec.requests, "secThrottled": sec.blocked,
            "elapsedMs": int((time.monotonic() - t0) * 1000),
        }
        await Actor.set_value("SUMMARY", summary)
        await Actor.set_status_message(f"{pushed} SEC records ({mode}) in {summary['elapsedMs'] / 1000:.1f}s")
        Actor.log.info(f"SEC EDGAR run complete: mode={mode}, recordsPushed={pushed}, requests={sec.requests}")
