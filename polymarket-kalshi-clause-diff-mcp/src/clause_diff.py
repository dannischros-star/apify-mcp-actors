"""Cross-venue matching, 8-dimension resolution clause diffing, and UMA dispute risk scoring."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

READ_ONLY_DISCLAIMER = (
    "Read-only informational resolution-clause comparison data for quantitative research. "
    "Not legal, financial, or wagering advice. No order routing or execution functionality."
)

STOPWORDS = {
    "will", "the", "a", "an", "in", "on", "of", "to", "for", "by", "at", "be", "is", "are",
    "or", "and", "before", "after", "end", "this", "that", "from", "with", "into", "over",
    "under", "more", "than", "yes", "no", "market", "resolve", "resolves", "question",
    # Exclude calendar & generic contract-structure boilerplate so unrelated markets don't false-match
    "january", "february", "march", "april", "may", "june", "july", "august", "september",
    "october", "november", "december", "jan", "feb", "mar", "apr", "jun", "jul", "aug",
    "sep", "sept", "oct", "nov", "dec", "day", "month", "year", "time", "between", "above",
    "below", "less", "greater", "least", "upper", "lower", "bound", "target", "range",
    "effect", "pm", "am", "et", "utc", "hit", "reach", "close", "price", "rate", "percent",
    "next", "first", "last", "new", "win", "who", "what", "when", "how", "many", "any",
}

SUBJECTIVE_AMBIGUITY_PATTERNS = [
    (r"\bconsensus\s+of\s+credible\s+reporting\b", "Relies on 'consensus of credible reporting' (historical UMA dispute hotspot)"),
    (r"\bsole\s+discretion\b", "Grants 'sole discretion' to resolver/exchange"),
    (r"\bmaterially\b|\beffectively\b|\bsubstantially\b", "Contains subjective degree adverb ('materially / effectively / substantially')"),
    (r"\b50[-/\s]?50\b|\bunknown\s+outcome\b", "Explicit 50-50 / Unknown split payout risk under UMA dispute"),
    (r"\bpublicly\s+confirmed\b|\bwidely\s+reported\b", "Media-reporting trigger rather than single deterministic registry/filing"),
]

FINEPRINT_TRAP_PATTERNS = [
    (
        "COURT_INJUNCTION_OVERRIDE",
        r"\b(?:injunction|stayed|court\s+order|temporarily\s+blocked)\b",
        "Fine print includes judicial stay/injunction override that can flip or zero out settlement.",
    ),
    (
        "BANKRUPTCY_CARVEOUT",
        r"\b(?:order\s+for\s+relief|involuntary\s+petition|spv|subsidiary|receivership|out-of-court)\b",
        "Corporate bankruptcy clause distinguishes involuntary order-for-relief, SPVs, and out-of-court restructurings.",
    ),
    (
        "ANNOUNCEMENT_VS_COMPLETION",
        r"\b(?:announces?|announced|enters?\s+into\s+a\s+definitive\s+agreement)\b",
        "Check carefully whether trigger is mere public announcement vs. legal closing/consummation.",
    ),
    (
        "PRELIMINARY_VS_REVISED_PRINT",
        r"\b(?:preliminary|initial\s+release|first\s+estimate|revised|revisions?\s+(?:are\s+)?(?:not\s+)?ignored)\b",
        "Macro data release clause specifies preliminary vs. revised print handling (frequent cross-venue mismatch).",
    ),
    (
        "IMPEACHMENT_VS_CONVICTION",
        r"\b(?:house\s+of\s+representatives.*impeach|senate\s+conviction)\b",
        "Distinguishes House impeachment vote from Senate conviction/removal.",
    ),
    (
        "FDA_CRL_EXCLUSION",
        r"\b(?:complete\s+response\s+letter|crl|expanded\s+access|emergency\s+use|eua|bla|nda)\b",
        "FDA approval clause differentiates formal NDA/BLA approval from CRL or emergency/expanded access.",
    ),
    (
        "HTSUS_TARIFF_SCOPE",
        r"\b(?:htsus|section\s+232|trq|in-quota|smelt|cast|csms)\b",
        "Tariff clause pins specific HTSUS subheadings, TRQ quota rates, and official proclamation priority hierarchy.",
    ),
]

SOURCE_HINTS = {
    "FEDERAL_RESERVE": r"\b(?:federal\s+reserve|fomc|federalreserve\.gov)\b",
    "BLS_CPI_JOBS": r"\b(?:bureau\s+of\s+labor\s+statistics|bls\.gov|cpi-u)\b",
    "BEA_GDP_PCE": r"\b(?:bureau\s+of\s+economic\s+analysis|bea\.gov)\b",
    "SEC_EDGAR": r"\b(?:sec\.gov|edgar|form\s+8-k|form\s+10-k|s-1)\b",
    "FDA_OFFICIAL": r"\b(?:fda\.gov|food\s+and\s+drug\s+administration)\b",
    "FEDERAL_REGISTER": r"\b(?:federal\s+register|whitehouse\.gov|cbp\.gov)\b",
    "MEDIA_AP_REUTERS": r"\b(?:associated\s+press|reuters|bloomberg|new\s+york\s+times|credible\s+reporting)\b",
    "CRYPTO_EXCHANGE_PRICE": r"\b(?:binance|coinbase|cf\s+benchmarks|brti|coingecko)\b",
}


def _tokenize(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9]+", (text or "").lower())
    return {w for w in words if len(w) >= 2 and w not in STOPWORDS}


def _extract_numbers(text: str) -> set[str]:
    return set(re.findall(r"\b\d+(?:\.\d+)?%?\b", (text or "").lower()))


def _extract_years(text: str) -> set[str]:
    return set(re.findall(r"\b(?:202\d|203\d)\b", text or ""))


def _entity_tokens(text: str) -> set[str]:
    return {t for t in _tokenize(text) if not t.isdigit()}


def _parse_iso_dt(val: str) -> datetime | None:
    if not val:
        return None
    try:
        return datetime.fromisoformat(val.replace("Z", "+00:00"))
    except Exception:
        return None


def infer_polymarket_fee_rate(pm: dict[str, Any]) -> float:
    """Resolve 2026 Polymarket dynamic taker feeRate (0.00 Geopolitics, 0.01 Politics/Macro, 0.05 Tech/Finance/General)."""
    if isinstance(pm.get("feeRate"), (int, float)) and pm["feeRate"] >= 0:
        return float(pm["feeRate"])
    sched = str(pm.get("feeSchedule") or "").lower()
    cat = f"{pm.get('category', '')} {pm.get('title', '')}".lower()
    if "geopolit" in sched or any(k in cat for k in ("ceasefire", "invade", "war", "nato", "sanctions")):
        return 0.0
    if "politics" in sched or any(k in cat for k in ("fed ", "fomc", "cpi", "gdp", "inflation", "tariff", "impeach", "shutdown", "senate", "congress", "pardon")):
        return 0.01
    return 0.05


def compute_match_score(pm: dict[str, Any], ks: dict[str, Any]) -> float:
    """Compute conservative cross-venue event similarity score (0.0-1.0) with strict entity & year guards."""
    t_pm = _entity_tokens(pm.get("title", ""))
    t_ks = _entity_tokens(ks.get("title", ""))
    if not t_pm or not t_ks:
        return 0.0

    # Hard guard: explicit conflicting years (e.g., 2026 vs 2036) are never the same event
    y_pm = _extract_years(pm.get("title", ""))
    y_ks = _extract_years(ks.get("title", ""))
    if y_pm and y_ks and not (y_pm & y_ks):
        return 0.0

    inter = t_pm & t_ks
    if len(inter) < 2:
        return 0.0
    union = t_pm | t_ks
    jaccard = len(inter) / len(union)
    overlap = len(inter) / min(len(t_pm), len(t_ks))
    score = 0.55 * overlap + 0.45 * jaccard

    # Reward matching numeric thresholds (e.g., 25bps, $100k, 50%) and penalize conflicting numbers
    n_pm = _extract_numbers(pm.get("title", "")) - y_pm
    n_ks = _extract_numbers(ks.get("title", "")) - y_ks
    if n_pm and n_ks:
        if n_pm & n_ks:
            score = min(1.0, score + 0.12)
        else:
            score *= 0.65

    return round(min(1.0, score), 4)


def _detect_sources(text: str) -> set[str]:
    low = (text or "").lower()
    return {name for name, pat in SOURCE_HINTS.items() if re.search(pat, low)}


def _detect_timezone_markers(text: str) -> set[str]:
    markers: set[str] = set()
    if re.search(r"\b(?:et|est|edt|eastern\s+time)\b", text, re.IGNORECASE):
        markers.add("US_EASTERN")
    if re.search(r"\b(?:utc|gmt|coordinated\s+universal)\b", text, re.IGNORECASE):
        markers.add("UTC")
    if re.search(r"\b(?:pt|pst|pdt|pacific\s+time)\b", text, re.IGNORECASE):
        markers.add("US_PACIFIC")
    return markers


def _detect_boundary_ops(text: str) -> set[str]:
    ops: set[str] = set()
    low = (text or "").lower()
    if re.search(r"(?:at\s+least|or\s+more|or\s+higher|>=|≥|inclusive)", low):
        ops.add("INCLUSIVE_GTE")
    if re.search(r"(?:strictly\s+(?:above|greater|more)|exceeds|more\s+than|above\s+\d)", low):
        ops.add("STRICT_GT")
    return ops


def audit_uma_and_fineprint(pm: dict[str, Any]) -> tuple[int, str, list[dict[str, str]]]:
    """Score UMA Optimistic Oracle dispute risk (0-100) and surface headline-vs-fineprint traps."""
    desc = pm.get("description") or ""
    score = 15  # Baseline UMA optimistic oracle governance tail risk
    traps: list[dict[str, str]] = []

    if len(desc) >= 2500:
        score += 18
        traps.append({
            "code": "LONG_LEGAL_FINEPRINT",
            "severity": "MEDIUM",
            "summary": f"Complex resolution specification ({len(desc)} chars) — high risk of retail headline misinterpretation.",
        })
    elif len(desc) >= 1200:
        score += 10
    elif len(desc) < 160:
        score += 16
        traps.append({
            "code": "UNDERSPECIFIED_RULES",
            "severity": "HIGH",
            "summary": "Short/underspecified Polymarket resolution text increases UMA ambiguity dispute risk.",
        })

    if not pm.get("resolutionSource"):
        score += 10
        traps.append({
            "code": "NO_PINNED_PRIMARY_SOURCE",
            "severity": "MEDIUM",
            "summary": "No dedicated resolutionSource URL metadata field pinned on Gamma contract.",
        })

    subj_hits: list[str] = []
    for pat, note in SUBJECTIVE_AMBIGUITY_PATTERNS:
        if re.search(pat, desc, re.IGNORECASE):
            score += 14
            subj_hits.append(note)
    if subj_hits:
        traps.append({
            "code": "UMA_SUBJECTIVE_LANGUAGE",
            "severity": "HIGH",
            "summary": "; ".join(dict.fromkeys(subj_hits)),
        })

    for code, pat, note in FINEPRINT_TRAP_PATTERNS:
        if re.search(pat, desc, re.IGNORECASE):
            score += 9
            traps.append({
                "code": code,
                "severity": "MEDIUM",
                "summary": note,
            })

    score = max(0, min(100, score))
    tier = "CRITICAL" if score >= 75 else "HIGH" if score >= 55 else "MEDIUM" if score >= 35 else "LOW"
    return score, tier, traps


def diff_polymarket_vs_kalshi_clauses(
    pm: dict[str, Any],
    ks: dict[str, Any],
    match_score: float,
    clob_profile: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compare a paired Polymarket (UMA) and Kalshi (CFTC) market clause by clause."""
    pm_text = f"{pm.get('title', '')}\n{pm.get('description', '')}\n{pm.get('resolutionSource', '')}"
    ks_text = f"{ks.get('title', '')}\n{ks.get('description', '')}\n{ks.get('resolutionSource', '')}"

    flags: list[dict[str, Any]] = []

    # 1. Structural Oracle vs CFTC Jurisdiction Difference (always surfaced for quant risk sizing)
    flags.append({
        "code": "ORACLE_VS_CFTC_REGIME",
        "severity": "MEDIUM",
        "summary": "Polymarket settles via UMA Optimistic Oracle DVM token-holder disputes (48h+ lockup / 50-50 risk); Kalshi settles under CFTC-regulated exchange rulebook with exchange determination.",
    })

    # 2. Settlement Cutoff Timestamp & Timezone Comparison
    dt_pm = _parse_iso_dt(pm.get("endDateIso", ""))
    dt_ks = _parse_iso_dt(ks.get("endDateIso", ""))
    if dt_pm and dt_ks:
        diff_hours = abs((dt_pm - dt_ks).total_seconds()) / 3600.0
        if diff_hours >= 24.0:
            flags.append({
                "code": "SETTLEMENT_CUTOFF_DATE_DIFF",
                "severity": "CRITICAL" if diff_hours >= 168.0 else "HIGH",
                "summary": f"Contract expiration timestamps diverge by {diff_hours / 24.0:.1f} days (Polymarket: {pm.get('endDateIso')[:10]} vs Kalshi: {ks.get('endDateIso')[:10]}).",
                "polymarket": pm.get("endDateIso"),
                "kalshi": ks.get("endDateIso"),
            })
    tz_pm = _detect_timezone_markers(pm_text)
    tz_ks = _detect_timezone_markers(ks_text)
    if tz_pm and tz_ks and tz_pm != tz_ks:
        flags.append({
            "code": "SETTLEMENT_TIMEZONE_DIFF",
            "severity": "HIGH",
            "summary": f"Cutoff timezone specifications differ (Polymarket: {sorted(tz_pm)} vs Kalshi: {sorted(tz_ks)}) — risk of midnight boundary split.",
        })

    # 3. Authoritative Resolution Source Comparison
    src_pm = _detect_sources(pm_text)
    src_ks = _detect_sources(ks_text)
    if src_pm and src_ks and not (src_pm & src_ks):
        flags.append({
            "code": "RESOLUTION_SOURCE_MISMATCH",
            "severity": "CRITICAL",
            "summary": f"Primary resolution authorities diverge: Polymarket cites {sorted(src_pm)} whereas Kalshi cites {sorted(src_ks)}.",
            "polymarket": sorted(src_pm),
            "kalshi": sorted(src_ks),
        })
    elif "MEDIA_AP_REUTERS" in src_pm and "MEDIA_AP_REUTERS" not in src_ks:
        flags.append({
            "code": "MEDIA_CONSENSUS_VS_OFFICIAL_FILING",
            "severity": "HIGH",
            "summary": "Polymarket permits media consensus fallback while Kalshi anchors strictly to official agency/exchange source.",
        })

    # 4. Void / Postponement / Cancellation Asymmetry
    pm_void = bool(re.search(r"\b(?:50[-/\s]?50|cancel|void|postpone|reschedule)\b", pm_text, re.IGNORECASE))
    ks_void = bool(re.search(r"\b(?:last\s+traded|fair\s+value|postpone|cancel|expiration\s+value)\b", ks_text, re.IGNORECASE))
    if pm_void != ks_void:
        flags.append({
            "code": "VOID_CANCELLATION_ASYMMETRY",
            "severity": "MEDIUM",
            "summary": "Asymmetric cancellation/postponement payout rules detected across venues (e.g., 50/50 vs. last-traded/refund).",
        })

    # 5. Inclusive (>=) vs Strict (>) Boundary Divergence
    b_pm = _detect_boundary_ops(pm_text)
    b_ks = _detect_boundary_ops(ks_text)
    if b_pm and b_ks and b_pm != b_ks:
        flags.append({
            "code": "THRESHOLD_BOUNDARY_DIFF",
            "severity": "HIGH",
            "summary": f"Threshold inequality semantics may diverge at exact boundary (Polymarket: {sorted(b_pm)} vs Kalshi: {sorted(b_ks)}).",
        })

    # 6. Corporate Entity / Announcement vs Completion Divergence
    pm_ann = bool(re.search(r"\bannounc(?:e|ed|es|ement)\b", pm_text, re.IGNORECASE))
    ks_ann = bool(re.search(r"\bannounc(?:e|ed|es|ement)\b", ks_text, re.IGNORECASE))
    if pm_ann != ks_ann:
        flags.append({
            "code": "ANNOUNCEMENT_VS_COMPLETION_DIFF",
            "severity": "CRITICAL",
            "summary": "One venue resolves on public announcement while the other may require formal legal execution/filing.",
        })

    uma_score, uma_tier, traps = audit_uma_and_fineprint(pm)
    # Escalate UMA/basis risk score when severe cross-venue diffs exist
    crit_diffs = sum(1 for f in flags if f["severity"] == "CRITICAL")
    high_diffs = sum(1 for f in flags if f["severity"] == "HIGH")
    combined_risk = min(100, uma_score + crit_diffs * 12 + high_diffs * 6)
    risk_tier = "CRITICAL" if combined_risk >= 75 else "HIGH" if combined_risk >= 55 else "MEDIUM" if combined_risk >= 35 else "LOW"

    if crit_diffs > 0:
        compat = "TRAP_CLAUSE_MISMATCH"
    elif high_diffs > 0:
        compat = "CAUTION_MINOR_DIFF"
    else:
        compat = "COMPATIBLE_WITH_ORACLE_BASIS"

    p_pm = pm.get("yesProbability")
    p_ks = ks.get("yesProbability")
    prob_gap = round(abs(p_pm - p_ks), 4) if (isinstance(p_pm, (int, float)) and isinstance(p_ks, (int, float))) else None

    return {
        "auditId": f"pm:{pm['marketId']}|ks:{ks['marketId']}",
        "mode": "cross_venue_diff",
        "eventTitle": pm.get("title"),
        "kalshiTitle": ks.get("title"),
        "matchScore": match_score,
        "clauseCompatibility": compat,
        "umaDisputeRiskScore": combined_risk,
        "umaRiskTier": risk_tier,
        "probabilityGap": prob_gap,
        "clauseDiffCount": len(flags),
        "clauseDiffFlags": flags,
        "headlineVsFineprintTraps": traps,
        "fillableClobEdge": clob_profile or {},
        "polymarket": {
            "marketId": pm["marketId"],
            "title": pm["title"],
            "yesProbability": p_pm,
            "yesBid": pm.get("yesBid"),
            "yesAsk": pm.get("yesAsk"),
            "liquidity": pm.get("liquidity"),
            "volume24h": pm.get("volume24h"),
            "endDateIso": pm.get("endDateIso"),
            "resolutionSource": pm.get("resolutionSource"),
            "descriptionSnippet": (pm.get("description") or "")[:500],
            "url": pm.get("url"),
        },
        "kalshi": {
            "marketId": ks["marketId"],
            "title": ks["title"],
            "yesProbability": p_ks,
            "yesBid": ks.get("yesBid"),
            "yesAsk": ks.get("yesAsk"),
            "liquidity": ks.get("liquidity"),
            "volume24h": ks.get("volume24h"),
            "endDateIso": ks.get("endDateIso"),
            "resolutionSource": ks.get("resolutionSource"),
            "rulesSnippet": (ks.get("description") or "")[:500],
            "url": ks.get("url"),
        },
        "disclaimer": READ_ONLY_DISCLAIMER,
    }


def pair_polymarket_and_kalshi(
    pm_markets: list[dict[str, Any]],
    ks_markets: list[dict[str, Any]],
    min_match_score: float = 0.45,
) -> list[tuple[dict[str, Any], dict[str, Any], float]]:
    """Pair each Polymarket contract with its highest-scoring Kalshi counterpart above threshold."""
    pairs: list[tuple[dict[str, Any], dict[str, Any], float]] = []
    for pm in pm_markets:
        best_ks: dict[str, Any] | None = None
        best_score = 0.0
        for ks in ks_markets:
            sc = compute_match_score(pm, ks)
            if sc > best_score:
                best_score = sc
                best_ks = ks
        if best_ks is not None and best_score >= min_match_score:
            pairs.append((pm, best_ks, best_score))
    pairs.sort(key=lambda x: (x[2], x[0].get("volume24h", 0.0)), reverse=True)
    return pairs
