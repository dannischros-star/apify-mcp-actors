"""Cross-platform event matching and price-discrepancy / arbitrage math for prediction markets.

Pure functions (no I/O). Matching is deliberately conservative: two markets are paired only when their
canonicalized questions agree on entities, numbers, years, dates and direction, and their close times are
compatible. Every pair carries warnings when the resolution mechanics may differ (e.g. "touch $95k any time
before Dec 31" versus "price on Dec 31 at or above $95k"), because those are NOT the same bet.
"""
from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from datetime import datetime
from typing import Any

_MONTHS = {
    "january": "jan", "february": "feb", "march": "mar", "april": "apr", "may": "may", "june": "jun",
    "july": "jul", "august": "aug", "september": "sep", "sept": "sep", "october": "oct", "november": "nov",
    "december": "dec", "jan": "jan", "feb": "feb", "mar": "mar", "apr": "apr", "jun": "jun", "jul": "jul",
    "aug": "aug", "sep": "sep", "oct": "oct", "nov": "nov", "dec": "dec",
}

# Ordered phrase rewrites (applied on lowercase text with surrounding spaces).
_PHRASES: list[tuple[str, str]] = [
    (r"\bfederal reserve\b|\bthe fed\b|\bfomc\b", " fed "),
    (r"\binterest rates?\b|\bfed funds rate\b|\bfederal funds rate\b|\brates?\b", " rate "),
    (r"\bbasis points?\b|(?<=\d)\s?bps\b|\bbps\b|(?<=\d)\s?bp\b", " bps "),
    (r"\bno change\b|\bunchanged\b|\bpause\b|\bholds?\b|\bmaintain\b", " hold "),
    (r"\bdecreases?\b|\blowers?\b|\bcuts?\b|\breduces?\b|\breduction\b", " cut "),
    (r"\bincreases?\b|\braises?\b|\bhikes?\b", " hike "),
    (r"\bu\.?s\.?a?\.?\b|\bunited states\b|\bamerica\b", " us "),
    (r"\bbtc\b", " bitcoin "),
    (r"\beth\b|\bether\b", " ethereum "),
    (r"\bsol\b", " solana "),
    (r"\bxrp\b|\bripple\b", " xrp "),
    (r"\bdonald j\.? trump\b|\bdonald trump\b|\bpresident trump\b", " trump "),
    (r"\bgop\b|\brepublicans?\b", " republican "),
    (r"\bdems?\b|\bdemocrats?\b|\bdemocratic\b", " democrat "),
    (r"\bvice[- ]?president(ial)?\b|\bvp\b|\bveep\b|\brunning mate\b", " vicepresident "),
    (r"\bpotus\b|\bpresidential\b", " president "),
    (r"\bs&p ?500\b|\bspx\b|\bsp500\b", " sp500 "),
    (r"\bnasdaq[- ]?100\b|\bndx\b", " nasdaq100 "),
    (r"\bcpi\b|\bconsumer price index\b", " cpi "),
    (r"\bgdp\b|\bgross domestic product\b", " gdp "),
    (r"\bunemployment rate\b|\bjobless rate\b", " unemployment "),
    (r"\bend of (the )?year\b|\beoy\b", " dec "),
    (r"\bor (more|above|higher)\b|\bat least\b|\babove\b|\bover\b|\bmore than\b|\bgreater than\b|\bexceeds?\b", " above "),
    (r"\bor (less|below|lower)\b|\bat most\b|\bbelow\b|\bunder\b|\bless than\b|\bfewer than\b", " below "),
]
_STOPWORDS = {
    "will", "the", "a", "an", "of", "in", "on", "by", "to", "be", "is", "are", "at", "for", "and", "or", "after",
    "before", "than", "with", "from", "as", "this", "that", "its", "their", "his", "her", "who", "what", "which",
    "when", "how", "does", "do", "did", "any", "next", "meeting", "price", "market", "yes", "no", "win", "become",
    "between", "during", "reach", "hit", "be", "least", "most", "end", "s", "vs", "v",
}
_REGIONS = {
    "us", "uk", "australia", "canada", "china", "japan", "germany", "france", "india", "eurozone", "euro", "ecb",
    "mexico", "brazil", "russia", "ukraine", "israel", "iran", "korea", "taiwan", "italy", "spain", "turkey",
    "argentina", "venezuela", "poland", "netherlands", "sweden", "norway", "switzerland", "singapore", "boe", "boj",
}
_QUALIFIERS = {"coding", "math", "vision", "text", "video", "image", "webdev", "reasoning", "overall", "chinese", "open"}
_NEGATIONS = {"not", "never", "without", "fail", "fails", "lose", "loses", "lost", "defeat", "defeated", "miss", "misses"}
_BARRIER = re.compile(r"\b(reach|hit|touch|dip|drop|fall|surge|spike|ever|at any (point|time)|all[- ]time high)\b", re.I)
_TERMINAL = re.compile(r"\b(price on|close|closing|settle|on (jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)|at (\d|the end)|end of)\b", re.I)
_NUM = re.compile(r"(?<![a-z])([<>]=?|≥|≤)?\s?\$?\s?(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)\s?(?:(k|m|bn|b|t|tn)\b|(%))?\s?(\+)?\s?(bps\b)?", re.I)
_SOURCES = re.compile(
    r"\b(livebench|lmarena|lmsys|chatbot arena|artificial analysis|ap\b|associated press|decision desk|bls|bea|cme|"
    r"fedwatch|coinbase|binance|kraken|coingecko|coinmarketcap|bloomberg|reuters|rotten tomatoes|metacritic|"
    r"box office mojo|the numbers|imdb|spotify|billboard|youtube|x\.com|twitter|truth social|polymarket|kalshi)\b",
    re.I,
)


def _rewrite(text: str) -> str:
    t = " " + (text or "").lower().replace("’", "'") + " "
    for pat, rep in _PHRASES:
        t = re.sub(pat, rep, t)
    return t


def extract_features(title: str) -> dict[str, Any]:
    """Canonical tokens, numbers, years, month-day dates and direction flags of one market question."""
    t = _rewrite(title)
    years = set(re.findall(r"\b(20[2-4]\d)\b", t))
    dates: set[str] = set()
    for mon, day in re.findall(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+(\d{1,2})\b", t):
        dates.add(f"{_MONTHS.get(mon, mon)}{int(day)}")
    months = {_MONTHS[m] for m in re.findall(r"\b(" + "|".join(_MONTHS) + r")\b", t)}
    numbers: set[str] = set()
    for op, raw, suffix, pct, plus, bps in _NUM.findall(t):
        val = raw.replace(",", "")
        if val in years or re.fullmatch(r"20[2-4]\d", val):
            continue
        try:
            num = float(val)
        except ValueError:
            continue
        suf = (suffix or "").lower()
        if suf == "k":
            num *= 1_000
        elif suf == "m":
            num *= 1_000_000
        elif suf in ("b", "bn"):
            num *= 1_000_000_000
        elif suf in ("t", "tn"):
            num *= 1_000_000_000_000
        if bps or pct:
            tag = "bps" if bps else "%"
        else:
            tag = ""
        if plus or op in (">", ">=", "≥"):
            tag = "+" + tag
        elif op in ("<", "<=", "≤"):
            tag = "-" + tag
        # Day-of-month numbers that belong to a date are not thresholds.
        if not tag and num <= 31 and num == int(num) and any(re.fullmatch(r"[a-z]{3}" + str(int(num)), d) for d in dates):
            continue
        numbers.add(f"{num:g}{tag}")
    words = re.findall(r"[a-z][a-z0-9+&'-]*", t)
    tokens = {w.strip("'") for w in words if w not in _STOPWORDS and len(w) > 1 and w not in _MONTHS}
    tokens |= months
    direction = {d for d in ("above", "below", "cut", "hike", "hold") if f" {d} " in t}
    if " exactly " in t:
        direction.add("exact")
    style = "barrier" if _BARRIER.search(title or "") else ("terminal" if _TERMINAL.search(title or "") else "unknown")
    sources = {m.lower() for m in _SOURCES.findall(title or "")}
    return {"tokens": tokens, "numbers": numbers, "years": years, "dates": dates, "direction": direction,
            "style": style, "sources": sources, "months": months}


def _parse_time(val: Any) -> datetime | None:
    if not val or not isinstance(val, str):
        return None
    try:
        return datetime.fromisoformat(val.replace("Z", "+00:00"))
    except ValueError:
        return None


def pair_score(fa: dict[str, Any], fb: dict[str, Any], idf: dict[str, float],
               close_a: Any = None, close_b: Any = None) -> tuple[float, list[str]]:
    """Similarity in [0, 1] plus human-readable caveats; 0 means incompatible."""
    notes: list[str] = []
    if fa["years"] and fb["years"] and not (fa["years"] & fb["years"]):
        return 0.0, ["different years"]
    # Meaning-flipping differences are hard rejections, however similar the rest of the wording is.
    if ("vicepresident" in fa["tokens"]) != ("vicepresident" in fb["tokens"]):
        return 0.0, ["different office (president vs vice-president)"]
    reg_a, reg_b = fa["tokens"] & _REGIONS, fb["tokens"] & _REGIONS
    if reg_a and reg_b and not (reg_a & reg_b):
        return 0.0, ["different country/region"]
    neg_a, neg_b = fa["tokens"] & _NEGATIONS, fb["tokens"] & _NEGATIONS
    if bool(neg_a) != bool(neg_b):
        return 0.0, ["opposite framing (negation on one side)"]
    if fa["direction"] and fb["direction"]:
        conflict = {("above", "below"), ("below", "above"), ("cut", "hike"), ("hike", "cut"),
                    ("hold", "cut"), ("cut", "hold"), ("hold", "hike"), ("hike", "hold"),
                    ("exact", "above"), ("above", "exact"), ("exact", "below"), ("below", "exact")}
        if any((x, y) in conflict for x in fa["direction"] for y in fb["direction"]) and not (fa["direction"] & fb["direction"]):
            return 0.0, ["opposite direction"]
    inter = fa["tokens"] & fb["tokens"]
    union = fa["tokens"] | fb["tokens"]
    if not inter:
        return 0.0, []
    w_inter = sum(idf.get(t, 1.0) for t in inter)
    w_union = sum(idf.get(t, 1.0) for t in union)
    score = w_inter / w_union if w_union else 0.0
    na, nb = fa["numbers"], fb["numbers"]
    bound_a = fa["direction"] & {"above", "below", "exact"}
    bound_b = fb["direction"] & {"above", "below", "exact"}
    if na and nb and bound_a != bound_b:
        notes.append("threshold type differs (" + (", ".join(sorted(bound_a)) or "exact/unspecified") + " vs "
                     + (", ".join(sorted(bound_b)) or "exact/unspecified") + ")")
    if na and nb:
        if na == nb:
            score = min(1.0, score + 0.15)
        elif not (na & nb):
            return 0.0, ["different thresholds"]
        else:
            score *= 0.7
            notes.append("partially different numbers")
    elif na or nb:
        score *= 0.75
        notes.append("only one side states a threshold")
    if fa["dates"] and fb["dates"] and not (fa["dates"] & fb["dates"]):
        score *= 0.5
        notes.append("different dates")
    ma, mb = set(fa.get("months", set())), set(fb.get("months", set()))
    # "by December 31, 2027" and "in 2027" are the same deadline.
    if "dec31" in fa["dates"] and not mb:
        ma.discard("dec")
    if "dec31" in fb["dates"] and not ma:
        mb.discard("dec")
    qa, qb = fa["tokens"] & _QUALIFIERS, fb["tokens"] & _QUALIFIERS
    if qa != qb:
        notes.append("different category qualifier (" + (", ".join(sorted(qa)) or "none") + " vs " + (", ".join(sorted(qb)) or "none") + ")")
        score *= 0.85
    if ma != mb and (ma or mb):
        if ma and mb and not (ma & mb):
            score *= 0.6
        notes.append("deadlines may differ (" + (", ".join(sorted(ma)) or "year only") + " vs " + (", ".join(sorted(mb)) or "year only") + ")")
    ta, tb = _parse_time(close_a), _parse_time(close_b)
    if ta and tb:
        gap_days = abs((ta - tb).total_seconds()) / 86400
        if gap_days > 200:
            return 0.0, ["close times far apart"]
        if gap_days > 45:
            score *= 0.6
            notes.append(f"close times differ by {gap_days:.0f} days")
    if fa.get("sources", set()) != fb.get("sources", set()):
        sa = ", ".join(sorted(fa.get("sources") or [])) or "unspecified"
        sb = ", ".join(sorted(fb.get("sources") or [])) or "unspecified"
        notes.append(f"resolution source may differ ({sa} vs {sb})")
        score *= 0.9
    if {fa["style"], fb["style"]} == {"barrier", "terminal"}:
        notes.append("resolution differs: 'reach any time' vs 'price at a date'")
        score *= 0.85
    return round(min(score, 1.0), 4), notes


def match_markets(rows: list[dict[str, Any]], *, min_score: float = 0.6) -> list[dict[str, Any]]:
    """Greedy one-to-one matching across platforms. Returns pair dicts sorted by score."""
    feats = [extract_features(r.get("title") or "") for r in rows]
    df: Counter[str] = Counter()
    for f in feats:
        df.update(f["tokens"])
    n = max(1, len(rows))
    idf = {t: math.log(1 + n / c) for t, c in df.items()}
    index: dict[str, list[int]] = defaultdict(list)
    for i, f in enumerate(feats):
        for t in f["tokens"]:
            index[t].append(i)
    # Very common tokens would explode the candidate set without adding signal; pair_score still uses them.
    cap = max(60, min(400, int(0.3 * n)))
    candidates: dict[tuple[int, int], int] = {}
    for idxs in index.values():
        if len(idxs) > cap:
            continue
        for a_pos, i in enumerate(idxs):
            pi = rows[i].get("platform")
            for j in idxs[a_pos + 1:]:
                if pi != rows[j].get("platform"):
                    key = (i, j) if i < j else (j, i)
                    candidates[key] = candidates.get(key, 0) + 1
    scored: list[tuple[float, int, int, list[str]]] = []
    for (i, j), _shared in candidates.items():
        s, notes = pair_score(feats[i], feats[j], idf, rows[i].get("closeTimeIso"), rows[j].get("closeTimeIso"))
        if s >= min_score:
            scored.append((s, i, j, notes))
    scored.sort(key=lambda x: x[0], reverse=True)
    taken: set[tuple[int, str]] = set()
    pairs: list[dict[str, Any]] = []
    for s, i, j, notes in scored:
        pi, pj = rows[i].get("platform"), rows[j].get("platform")
        if (i, pj) in taken or (j, pi) in taken:
            continue
        taken.add((i, pj))
        taken.add((j, pi))
        pairs.append({"a": i, "b": j, "matchScore": s, "notes": notes})
    return pairs


def kalshi_taker_fee(price: float | None) -> float | None:
    """Kalshi general taker fee per $1 contract: ceil-to-cent of 0.07 * P * (1 - P) (approximation per contract)."""
    if price is None or not (0 < price < 1):
        return None
    return round(math.ceil(0.07 * price * (1 - price) * 100) / 100, 4)


def arbitrage(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    """Two-leg YES/NO arbitrage between binary markets a and b (assumes identical resolution)."""
    out: dict[str, Any] = {"grossEdge": None, "netEdgeEstimate": None, "strategy": None}
    pa, pb = a.get("yesProbability"), b.get("yesProbability")
    if isinstance(pa, (int, float)) and isinstance(pb, (int, float)):
        out["probabilityGap"] = round(abs(pa - pb), 4)
    best = None
    for buy_yes, buy_no in ((a, b), (b, a)):
        ask_yes = buy_yes.get("yesAsk")
        bid_yes_other = buy_no.get("yesBid")
        if not isinstance(ask_yes, (int, float)) or not isinstance(bid_yes_other, (int, float)):
            continue
        if not (0 < ask_yes < 1) or not (0 < bid_yes_other < 1):
            continue
        no_cost = 1.0 - bid_yes_other
        edge = 1.0 - ask_yes - no_cost
        fees = 0.0
        for leg, px in ((buy_yes, ask_yes), (buy_no, no_cost)):
            if leg.get("platform") == "kalshi":
                fees += kalshi_taker_fee(px) or 0.0
        cand = {
            "grossEdge": round(edge, 4),
            "netEdgeEstimate": round(edge - fees, 4),
            "strategy": (
                f"Buy YES on {buy_yes['platform']} at {ask_yes:.3f} + buy NO on {buy_no['platform']} at {no_cost:.3f}"
            ),
            "totalCostPerPair": round(ask_yes + no_cost, 4),
        }
        if best is None or cand["grossEdge"] > best["grossEdge"]:
            best = cand
    if best:
        out.update(best)
    return out
