"""Apify Actor: SEC EDGAR Filings, Form D Startup Funding & XBRL Financials API (MCP Ready)."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlencode
import httpx
from apify import Actor

from .edgar import extract_xbrl_financials, parse_form_d_xml

SEC_HEADERS = {
    "User-Agent": "ApifySecEdgarMcp/1.0 (automated-research@apify-actor.example)",
    "Accept": "application/json, application/xml, text/xml, */*",
    "Accept-Encoding": "gzip, deflate",
}
SEC_MIN_INTERVAL = 0.16  # <= 6.25 req/s (SEC fair-access limit is 10 req/s)


async def sec_get(client: httpx.AsyncClient, url: str, retries: int = 4) -> httpx.Response | None:
    for attempt in range(retries):
        await asyncio.sleep(SEC_MIN_INTERVAL)
        try:
            r = await client.get(url, follow_redirects=True)
            if r.status_code == 200:
                return r
            if r.status_code in (429, 500, 502, 503, 504):
                await asyncio.sleep(1.5 * (attempt + 1))
                continue
            Actor.log.warning(f"SEC HTTP {r.status_code} for {url}")
            return None
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            Actor.log.warning(f"SEC transport error ({type(exc).__name__}) on {url} (attempt {attempt + 1}/{retries})")
            if attempt + 1 < retries:
                await asyncio.sleep(1.5 * (attempt + 1))
    return None


async def resolve_cik(client: httpx.AsyncClient, ticker_or_cik: str) -> tuple[str | None, str | None]:
    raw = (ticker_or_cik or "").strip()
    if not raw:
        return None, None
    if raw.isdigit():
        return raw.zfill(10), None
    r = await sec_get(client, "https://www.sec.gov/files/company_tickers.json")
    if not r:
        return None, None
    target = raw.upper()
    data = r.json()
    for entry in data.values():
        if str(entry.get("ticker", "")).upper() == target:
            return str(entry["cik_str"]).zfill(10), entry.get("title")
    return None, None


def _date_bounds(inp: dict[str, Any]) -> tuple[str, str]:
    now = datetime.now(timezone.utc).date()
    end_dt = (inp.get("endDate") or "").strip() or now.isoformat()
    start_dt = (inp.get("startDate") or "").strip()
    if not start_dt:
        days = max(1, min(3650, int(inp.get("lookbackDays", 30))))
        start_dt = (now - timedelta(days=days)).isoformat()
    return start_dt, end_dt


async def run_efts_search(
    client: httpx.AsyncClient,
    *,
    mode: str,
    query: str,
    forms: list[str],
    start_dt: str,
    end_dt: str,
    max_results: int,
    parse_form_d: bool,
    min_offering_usd: float,
) -> int:
    pushed = 0
    seen_adsh: set[str] = set()
    page_from = 0
    page_size = 50
    max_scan = min(400, max_results * (4 if min_offering_usd > 0 else 2))

    while pushed < max_results and page_from < max_scan:
        params: dict[str, Any] = {
            "dateRange": "custom",
            "startdt": start_dt,
            "enddt": end_dt,
            "from": page_from,
        }
        if query:
            params["q"] = f'"{query}"' if " " not in query else query
        if forms:
            params["forms"] = ",".join(forms)

        url = f"https://efts.sec.gov/LATEST/search-index?{urlencode(params)}"
        r = await sec_get(client, url)
        if not r:
            break
        hits = (r.json().get("hits") or {}).get("hits") or []
        if not hits:
            break

        batch: list[dict[str, Any]] = []
        for h in hits:
            if pushed + len(batch) >= max_results:
                break
            src = h.get("_source") or {}
            adsh = src.get("adsh") or ""
            if adsh and adsh in seen_adsh:
                continue
            if adsh:
                seen_adsh.add(adsh)

            ciks = src.get("ciks") or []
            cik10 = str(ciks[0]).zfill(10) if ciks else ""
            cik_int = str(int(cik10)) if cik10.isdigit() else ""
            adsh_nodash = adsh.replace("-", "")
            doc_file = (h.get("_id") or "").split(":", 1)[1] if ":" in (h.get("_id") or "") else ""
            filing_url = (
                f"https://www.sec.gov/Archives/edgar/data/{cik_int}/{adsh_nodash}/{doc_file}"
                if cik_int and adsh_nodash and doc_file
                else f"https://www.sec.gov/edgar/browse/?CIK={cik10}"
            )

            names = src.get("display_names") or []
            locs = src.get("biz_locations") or []
            rec: dict[str, Any] = {
                "mode": mode,
                "entityName": names[0] if names else cik10,
                "cik": cik10,
                "form": src.get("form"),
                "filingDate": src.get("file_date"),
                "accessionNumber": adsh,
                "location": locs[0] if locs else None,
                "industryGroup": None,
                "totalOfferingAmountUsd": None,
                "totalAmountSoldUsd": None,
                "executives": [],
                "filingUrl": filing_url,
            }

            if mode == "form_d_funding" and parse_form_d and cik_int and adsh_nodash:
                xml_url = f"https://www.sec.gov/Archives/edgar/data/{cik_int}/{adsh_nodash}/primary_doc.xml"
                rx = await sec_get(client, xml_url)
                if rx:
                    try:
                        parsed = parse_form_d_xml(rx.text)
                        rec.update({k: v for k, v in parsed.items() if v is not None or k not in rec})
                        rec["xmlUrl"] = xml_url
                    except Exception as exc:
                        Actor.log.debug(f"Could not parse Form D XML {xml_url}: {exc}")

            if mode == "form_d_funding" and min_offering_usd > 0:
                amt = max(rec.get("totalOfferingAmountUsd") or 0.0, rec.get("totalAmountSoldUsd") or 0.0)
                if amt < min_offering_usd:
                    continue

            batch.append(rec)

        if batch:
            res = await Actor.push_data(batch, charged_event_name="sec-record")
            pushed += len(batch)
            if res and getattr(res, "event_charge_limit_reached", False):
                Actor.log.warning("User max charge limit reached; stopping cleanly.")
                break

        if len(hits) < page_size:
            break
        page_from += len(hits)

    return pushed


async def run_company_filings(
    client: httpx.AsyncClient,
    *,
    ticker_or_cik: str,
    forms: list[str],
    start_dt: str | None,
    max_results: int,
) -> int:
    cik10, title = await resolve_cik(client, ticker_or_cik)
    if not cik10:
        await Actor.fail(status_message=f"Could not resolve ticker or CIK '{ticker_or_cik}' in SEC EDGAR.")
        return 0
    r = await sec_get(client, f"https://data.sec.gov/submissions/CIK{cik10}.json")
    if not r:
        await Actor.fail(status_message=f"Failed to fetch SEC submissions for CIK {cik10}.")
        return 0
    data = r.json()
    entity = data.get("name") or title or cik10
    recent = (data.get("filings") or {}).get("recent") or {}
    form_list = recent.get("form") or []
    dates = recent.get("filingDate") or []
    acc_list = recent.get("accessionNumber") or []
    docs = recent.get("primaryDocument") or []
    descs = recent.get("primaryDocDescription") or []
    allowed = {f.upper() for f in (forms or ["10-K", "10-Q", "8-K"])}
    cik_int = str(int(cik10))

    batch: list[dict[str, Any]] = []
    for i, form in enumerate(form_list):
        if len(batch) >= max_results:
            break
        if allowed and str(form).upper() not in allowed:
            continue
        fdate = dates[i] if i < len(dates) else ""
        if start_dt and fdate and fdate < start_dt:
            continue
        acc = acc_list[i] if i < len(acc_list) else ""
        doc = docs[i] if i < len(docs) else ""
        filing_url = f"https://www.sec.gov/Archives/edgar/data/{cik_int}/{acc.replace('-', '')}/{doc}" if acc and doc else f"https://www.sec.gov/edgar/browse/?CIK={cik10}"
        batch.append({
            "mode": "company_filings",
            "entityName": entity,
            "ticker": ticker_or_cik.upper(),
            "cik": cik10,
            "form": form,
            "filingDate": fdate,
            "accessionNumber": acc,
            "description": descs[i] if i < len(descs) else None,
            "sicDescription": data.get("sicDescription"),
            "location": data.get("stateOfIncorporation"),
            "industryGroup": data.get("sicDescription"),
            "totalOfferingAmountUsd": None,
            "totalAmountSoldUsd": None,
            "executives": [],
            "filingUrl": filing_url,
        })

    if batch:
        await Actor.push_data(batch, charged_event_name="sec-record")
    return len(batch)


async def run_company_financials(
    client: httpx.AsyncClient,
    *,
    ticker_or_cik: str,
    fiscal_period: str,
    max_results: int,
) -> int:
    cik10, _ = await resolve_cik(client, ticker_or_cik)
    if not cik10:
        await Actor.fail(status_message=f"Could not resolve ticker or CIK '{ticker_or_cik}' in SEC EDGAR.")
        return 0
    r = await sec_get(client, f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik10}.json")
    if not r:
        await Actor.fail(status_message=f"Failed to fetch SEC XBRL companyfacts for CIK {cik10}.")
        return 0
    rows = extract_xbrl_financials(r.json(), cik=cik10, fiscal_period=fiscal_period, max_results=max_results)
    if rows:
        await Actor.push_data(rows, charged_event_name="sec-record")
    return len(rows)


async def main() -> None:
    async with Actor:
        inp: dict[str, Any] = await Actor.get_input() or {}
        mode = str(inp.get("mode") or "form_d_funding").strip()
        max_results = max(1, min(500, int(inp.get("maxResults", 10))))
        forms = [str(f).strip() for f in (inp.get("forms") or []) if str(f).strip()]
        query = (inp.get("query") or "").strip()
        start_dt, end_dt = _date_bounds(inp)

        async with httpx.AsyncClient(headers=SEC_HEADERS, timeout=httpx.Timeout(30.0, connect=15.0)) as client:
            if mode == "form_d_funding":
                pushed = await run_efts_search(
                    client,
                    mode=mode,
                    query=query,
                    forms=forms or ["D", "D/A"],
                    start_dt=start_dt,
                    end_dt=end_dt,
                    max_results=max_results,
                    parse_form_d=bool(inp.get("parseFormDXml", True)),
                    min_offering_usd=max(0.0, float(inp.get("minOfferingUsd", 0) or 0)),
                )
            elif mode == "fulltext_search":
                pushed = await run_efts_search(
                    client,
                    mode=mode,
                    query=query or "artificial intelligence",
                    forms=forms,
                    start_dt=start_dt,
                    end_dt=end_dt,
                    max_results=max_results,
                    parse_form_d=False,
                    min_offering_usd=0.0,
                )
            elif mode == "company_filings":
                pushed = await run_company_filings(
                    client,
                    ticker_or_cik=str(inp.get("tickerOrCik") or "AAPL"),
                    forms=forms,
                    start_dt=(inp.get("startDate") or "").strip() or None,
                    max_results=max_results,
                )
            elif mode == "company_financials":
                pushed = await run_company_financials(
                    client,
                    ticker_or_cik=str(inp.get("tickerOrCik") or "AAPL"),
                    fiscal_period=str(inp.get("fiscalPeriod") or "annual"),
                    max_results=max_results,
                )
            else:
                await Actor.fail(status_message=f"Unsupported mode: {mode}")
                return

        await Actor.set_value("SUMMARY", {"mode": mode, "recordsPushed": pushed, "startDate": start_dt, "endDate": end_dt})
        Actor.log.info(f"SEC EDGAR run complete: mode={mode}, recordsPushed={pushed}")
