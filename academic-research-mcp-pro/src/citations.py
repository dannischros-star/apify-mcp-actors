"""Offline citation formatting (APA 7 + BibTeX) for merged paper records.

Pure functions only: no network calls, so every record gets ready-to-paste citations at zero latency.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any

_PARTICLES = {
    "van", "von", "der", "den", "de", "del", "della", "dei", "di", "da", "dos", "das", "du",
    "la", "le", "lo", "ter", "ten", "bin", "ibn", "al", "el", "st", "st.", "y", "zu",
}
_TITLE_STOPWORDS = {
    "a", "an", "the", "on", "of", "in", "for", "to", "and", "with", "towards", "toward", "via",
    "from", "by", "at", "is", "are", "do", "does", "can", "how", "what", "why", "when", "into",
}
_INITIALS_TOKEN = re.compile(r"^[A-Z]{1,3}$")


def _initial_of(part: str) -> str:
    """'Jean-Paul' -> 'J.-P.', 'J.' -> 'J.', 'john' -> 'J.'."""
    pieces = [p for p in re.split(r"(-)", part) if p]
    out = []
    for p in pieces:
        if p == "-":
            out.append("-")
            continue
        letters = [ch for ch in p if ch.isalpha()]
        if letters:
            out.append(letters[0].upper() + ".")
    return "".join(out)


def split_name(full: str) -> tuple[str, str]:
    """Split an author string into (family, given).

    Handles "Family, Given", PubMed/Europe PMC style "Family AB", and natural order "Given Middle Family"
    including lowercase particles ("Ludwig van Beethoven" -> ("van Beethoven", "Ludwig")).
    """
    s = " ".join(str(full or "").replace(" ", " ").split()).strip().strip(",")
    if not s:
        return "", ""
    if "," in s:
        family, given = s.split(",", 1)
        return family.strip(), given.strip()
    tokens = s.split(" ")
    if len(tokens) == 1:
        return tokens[0], ""
    last = tokens[-1].replace(".", "")
    if _INITIALS_TOKEN.match(last) and len(tokens) >= 2 and not tokens[0].endswith("."):
        # PubMed style: "Smith JA" / "van der Berg M"
        return " ".join(tokens[:-1]), " ".join(ch + "." for ch in last)
    # Natural order: family = last token plus any lowercase particles before it.
    idx = len(tokens) - 1
    while idx - 1 >= 1 and tokens[idx - 1].lower() in _PARTICLES:
        idx -= 1
    return " ".join(tokens[idx:]), " ".join(tokens[:idx])


def _given_initials(given: str) -> str:
    if not given:
        return ""
    parts = [p for p in re.split(r"\s+", given.replace(".", ". ").strip()) if p]
    return " ".join(i for i in (_initial_of(p) for p in parts) if i)


def author_parts(rec: dict[str, Any]) -> list[tuple[str, str]]:
    """(family, given) pairs: structured Crossref names when available, otherwise parsed display names."""
    parts = rec.get("_authorParts")
    authors = rec.get("authors") or []
    if isinstance(parts, list) and parts and len(parts) == len(authors):
        return [(str(p[0] or ""), str(p[1] or "")) for p in parts if p and p[0]]
    return [split_name(a) for a in authors if a and str(a).strip()]


def _apa_from_parts(family: str, given: str) -> str:
    initials = _given_initials(given)
    return f"{family}, {initials}" if initials else family


def apa_author(full: str) -> str:
    return _apa_from_parts(*split_name(full))


def apa_author_list(authors: list[str], total_count: int | None = None, parts: list[tuple[str, str]] | None = None) -> str:
    """APA 7 reference-list author formatting (1, 2, 3–20, 21+ authors)."""
    if parts is None:
        parts = [split_name(a) for a in authors if a and str(a).strip()]
    names = [_apa_from_parts(f, g) for f, g in parts if f]
    if not names:
        return ""
    truncated = total_count is not None and total_count > len(names)
    if len(names) >= 21 and not truncated:
        return ", ".join(names[:19]) + ", . . . " + names[-1]
    if truncated:
        return ", ".join(names) + ", et al."
    if len(names) == 1:
        return names[0]
    if len(names) == 2:
        return f"{names[0]}, & {names[1]}"
    return ", ".join(names[:-1]) + ", & " + names[-1]


def _ensure_terminal_punct(text: str) -> str:
    text = text.strip()
    return text if text.endswith((".", "?", "!")) else text + "."


def _arxiv_base_id(arxiv_id: str | None) -> str | None:
    if not arxiv_id:
        return None
    return re.sub(r"v\d+$", "", str(arxiv_id).strip()) or None


def _format_pages(pages: str | None, *, bibtex: bool) -> str | None:
    if not pages:
        return None
    p = str(pages).strip().replace("–", "-").replace("—", "-")
    p = re.sub(r"\s*-+\s*", "-", p)
    if not p or p == "-":
        return None
    return p.replace("-", "--") if bibtex else p.replace("-", "–")


def format_apa(rec: dict[str, Any]) -> str:
    authors = apa_author_list(rec.get("authors") or [], rec.get("authorCount"), author_parts(rec))
    year = rec.get("year")
    title = (rec.get("title") or "").strip()
    venue = (rec.get("venue") or "").strip()
    doi = rec.get("doi")
    arxiv = _arxiv_base_id(rec.get("arxivId"))
    is_arxiv_only = bool(arxiv) and (not venue or venue.lower().startswith("arxiv"))
    parts: list[str] = []
    head = authors if authors else ""
    date_part = f"({year})." if year else "(n.d.)."
    if head:
        parts.append(f"{_ensure_terminal_punct(head) if not head.endswith('.') else head} {date_part}")
    else:
        parts.append(date_part)
    if is_arxiv_only:
        parts.append(f"{title.rstrip('.')} (arXiv:{arxiv}). arXiv.")
        link = f"https://doi.org/{doi}" if doi else f"https://doi.org/10.48550/arXiv.{arxiv}"
    else:
        if title:
            parts.append(_ensure_terminal_punct(title))
        if venue:
            vol = rec.get("volume")
            iss = rec.get("issue")
            pages = _format_pages(rec.get("pages"), bibtex=False)
            v = venue
            if vol:
                v += f", {vol}"
                if iss:
                    v += f"({iss})"
            if pages:
                v += f", {pages}"
            parts.append(v + ".")
        link = f"https://doi.org/{doi}" if doi else (rec.get("url") or "")
    if link:
        parts.append(link)
    return " ".join(p for p in parts if p).strip()


def _ascii_fold(text: str) -> str:
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")


def citation_key(rec: dict[str, Any]) -> str:
    parts = author_parts(rec)
    family = parts[0][0] if parts else "anon"
    fam = re.sub(r"[^a-z]", "", _ascii_fold(family).lower()) or "anon"
    year = str(rec.get("year") or "nd")
    word = "paper"
    for tok in re.findall(r"[A-Za-z0-9]+", _ascii_fold(rec.get("title") or "")):
        if tok.lower() not in _TITLE_STOPWORDS:
            word = tok.lower()
            break
    return f"{fam}{year}{word}"


_BIBTEX_ESCAPES = [
    ("\\", r"\textbackslash{}"),
    ("{", r"\{"),
    ("}", r"\}"),
    ("&", r"\&"),
    ("%", r"\%"),
    ("$", r"\$"),
    ("#", r"\#"),
    ("_", r"\_"),
    ("~", r"\textasciitilde{}"),
    ("^", r"\textasciicircum{}"),
]


def bibtex_escape(text: str) -> str:
    out = []
    for ch in str(text):
        rep = next((r for c, r in _BIBTEX_ESCAPES if c == ch), None)
        out.append(rep if rep is not None else ch)
    return "".join(out)


def _bibtex_entry_type(rec: dict[str, Any]) -> str:
    wtype = (rec.get("type") or "").lower()
    stype = (rec.get("sourceType") or "").lower()
    venue = rec.get("venue") or ""
    if wtype in ("proceedings-article", "conference-paper") or stype == "conference":
        return "inproceedings"
    if wtype in ("book-chapter",):
        return "incollection"
    if wtype in ("book", "monograph", "edited-book"):
        return "book"
    if wtype in ("dissertation",):
        return "phdthesis"
    if wtype in ("report",):
        return "techreport"
    if wtype in ("dataset",):
        return "misc"
    if rec.get("arxivId") and (not venue or venue.lower().startswith("arxiv")):
        return "article"  # Google Scholar convention: journal = {arXiv preprint arXiv:XXXX}
    if wtype in ("posted-content", "preprint"):
        return "misc"
    return "article" if venue else "misc"


def format_bibtex(rec: dict[str, Any], key: str | None = None) -> str:
    entry = _bibtex_entry_type(rec)
    key = key or citation_key(rec)
    fields: list[tuple[str, str]] = []
    title = (rec.get("title") or "").strip()
    if title:
        fields.append(("title", "{" + bibtex_escape(title) + "}"))
    authors = []
    for fam, giv in author_parts(rec):
        if fam:
            authors.append(bibtex_escape(f"{fam}, {giv}" if giv else fam))
    if authors:
        if rec.get("authorCount") and rec["authorCount"] > len(authors):
            authors.append("others")
        fields.append(("author", " and ".join(authors)))
    venue = (rec.get("venue") or "").strip()
    arxiv = _arxiv_base_id(rec.get("arxivId"))
    if entry == "article":
        if arxiv and (not venue or venue.lower().startswith("arxiv")):
            fields.append(("journal", f"arXiv preprint arXiv:{arxiv}"))
        elif venue:
            fields.append(("journal", bibtex_escape(venue)))
    elif entry in ("inproceedings", "incollection") and venue:
        fields.append(("booktitle", bibtex_escape(venue)))
    elif entry == "phdthesis" and venue:
        fields.append(("school", bibtex_escape(venue)))
    elif entry == "techreport" and venue:
        fields.append(("institution", bibtex_escape(venue)))
    elif entry in ("misc", "book") and venue:
        fields.append(("howpublished" if entry == "misc" else "publisher", bibtex_escape(venue)))
    if rec.get("year"):
        fields.append(("year", str(rec["year"])))
    if rec.get("volume"):
        fields.append(("volume", bibtex_escape(str(rec["volume"]))))
    if rec.get("issue"):
        fields.append(("number", bibtex_escape(str(rec["issue"]))))
    pages = _format_pages(rec.get("pages"), bibtex=True)
    if pages:
        fields.append(("pages", pages))
    if rec.get("doi"):
        fields.append(("doi", bibtex_escape(rec["doi"])))
    if rec.get("url"):
        fields.append(("url", rec["url"]))
    if arxiv:
        fields.append(("eprint", arxiv))
        fields.append(("archivePrefix", "arXiv"))
    if rec.get("pmid"):
        fields.append(("pmid", str(rec["pmid"])))
    body = ",\n".join(f"  {k} = {{{v}}}" for k, v in fields)
    return f"@{entry}{{{key},\n{body}\n}}"


def add_citations(records: list[dict[str, Any]]) -> None:
    """Attach citationKey, citationApa and bibtex to each record in place (keys unique within the batch)."""
    used: dict[str, int] = {}
    for rec in records:
        base = citation_key(rec)
        n = used.get(base, 0)
        used[base] = n + 1
        key = base if n == 0 else f"{base}{chr(ord('a') + min(n - 1, 25))}"
        rec["citationKey"] = key
        rec["citationApa"] = format_apa(rec)
        rec["bibtex"] = format_bibtex(rec, key)
