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
