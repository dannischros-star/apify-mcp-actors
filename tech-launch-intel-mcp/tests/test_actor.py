"""Unit tests for Tech Launch Intel MCP."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.signals import (
    filter_and_sort_signals,
    parse_devto_article,
    parse_github_repo,
    parse_hf_paper,
    parse_hn_hit,
)


def test_parse_all_sources_and_sort():
    hn = parse_hn_hit(
        {
            "objectID": "42000001",
            "title": "Show HN: Ultra-fast local MCP server in Rust",
            "url": "https://example.com/mcp-rust",
            "author": "builder",
            "points": 312,
            "num_comments": 95,
            "created_at": "2026-11-29T10:00:00Z",
            "_tags": ["story", "show_hn", "author_builder"],
        }
    )
    assert hn["signalType"] == "show_hn"
    assert hn["score"] == 312

    gh = parse_github_repo(
        {
            "id": 999,
            "full_name": "acme/agent-router",
            "description": "Zero-latency agent router",
            "owner": {"login": "acme"},
            "stargazers_count": 1450,
            "open_issues_count": 21,
            "language": "Python",
            "topics": ["mcp", "agents"],
            "created_at": "2026-11-25T08:00:00Z",
            "html_url": "https://github.com/acme/agent-router",
        }
    )
    assert gh["score"] == 1450
    assert "Python" in gh["tags"]

    hf = parse_hf_paper(
        {
            "title": "Scaling Test-Time Compute for Agents",
            "summary": "A concise abstract.",
            "publishedAt": "2026-11-30T01:00:00Z",
            "numComments": 14,
            "organization": {"name": "DeepLab"},
            "paper": {"id": "2611.99999", "upvotes": 180, "authors": [{"name": "Jane Doe"}]},
        }
    )
    assert hf["url"] == "https://arxiv.org/abs/2611.99999"
    assert hf["score"] == 180

    dev = parse_devto_article(
        {
            "id": 555,
            "title": "Building MCP Tools in Python",
            "description": "Step-by-step guide",
            "user": {"username": "pydev"},
            "positive_reactions_count": 88,
            "comments_count": 12,
            "tag_list": ["python", "ai"],
            "published_timestamp": "2026-11-28T12:00:00Z",
            "url": "https://dev.to/pydev/mcp-python",
        }
    )
    assert dev["score"] == 88

    ranked = filter_and_sort_signals([dev, hf, hn, gh], min_score=100, sort_by="score", max_results=10)
    assert [r["source"] for r in ranked] == ["github", "hackernews", "huggingface_papers"]


# ---------------------------------------------------------------- v1.1: balancing, velocity, cross-source merge
from datetime import datetime, timedelta, timezone

from src.signals import (
    _percentiles,
    canonical_url,
    merge_cross_source,
    parse_lobsters_story,
    score_signals,
)

NOW = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)


def _sig(source, sid, score, hours_ago, url=None, comments=0):
    return {"source": source, "id": sid, "title": f"{source} {sid}", "score": score, "commentCount": comments,
            "publishedAt": (NOW - timedelta(hours=hours_ago)).isoformat(), "url": url or f"https://{source}.x/{sid}"}


def test_percentiles_handle_ties_and_single_values():
    assert _percentiles([5.0]) == [1.0]
    assert _percentiles([1.0, 2.0, 3.0]) == [0.0, 0.5, 1.0]
    assert _percentiles([1.0, 1.0, 3.0]) == [0.25, 0.25, 1.0]


def test_balanced_ranking_stops_github_from_drowning_other_sources():
    rows = [_sig("github", f"g{i}", 5000 - i * 100, 72) for i in range(20)]
    rows += [_sig("hackernews", f"h{i}", 400 - i * 20, 10) for i in range(10)]
    rows += [_sig("huggingface_papers", f"p{i}", 80 - i * 5, 20) for i in range(8)]
    score_signals(rows, now=NOW)
    raw = filter_and_sort_signals(rows, sort_by="score", max_results=10)
    balanced = filter_and_sort_signals(rows, sort_by="score", max_results=10, balance_sources=True)
    assert {r["source"] for r in raw} == {"github"}
    assert {r["source"] for r in balanced} == {"github", "hackernews", "huggingface_papers"}
    assert all(0 <= r["normalizedScore"] <= 100 for r in rows)


def test_small_samples_are_shrunk_and_velocity_computed():
    rows = [_sig("lobsters", "l1", 1, 24)] + [_sig("hackernews", f"h{i}", 300 + i, 24) for i in range(30)]
    score_signals(rows, now=NOW)
    lone = rows[0]
    assert lone["normalizedScore"] < 80  # best-of-1 is not a sure-fire breakout
    assert rows[1]["velocityPerDay"] == 300.0 and rows[1]["ageHours"] == 24.0


def test_cross_source_merge_and_canonical_urls():
    assert canonical_url("https://www.github.com/Acme/Agent-Router.git?utm_source=hn") == "github.com/acme/agent-router"
    assert canonical_url("https://arxiv.org/pdf/2611.01234") == canonical_url("https://huggingface.co/papers/2611.01234")
    gh = _sig("github", "1", 1500, 48, url="https://github.com/acme/agent-router")
    hn = _sig("hackernews", "2", 300, 10, url="https://github.com/acme/agent-router", comments=90)
    other = _sig("hackernews", "3", 50, 10)
    rows = [gh, hn, other]
    score_signals(rows, now=NOW)
    merged = merge_cross_source(rows)
    assert len(merged) == 2
    top = next(r for r in merged if r["alsoOn"])
    assert {top["source"], top["alsoOn"][0]["source"]} == {"github", "hackernews"}


def test_parse_lobsters_story():
    rec = parse_lobsters_story({"short_id": "abc", "title": "Roc 0.1.0", "url": "https://roc-lang.org", "score": 56,
                                "comment_count": 14, "created_at": "2026-11-30T06:52:37-06:00", "tags": ["release"],
                                "submitter_user": "rtf", "comments_url": "https://lobste.rs/s/abc"})
    assert rec["source"] == "lobsters" and rec["score"] == 56 and rec["discussionUrl"] == "https://lobste.rs/s/abc"
