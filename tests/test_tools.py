"""
Tool tests — run with:  pytest tests/ -v

The no-API tests cover every required failure mode and need no GROQ_API_KEY.
The LLM tests are skipped automatically when GROQ_API_KEY is absent.
"""
import os

import pytest

from tools import (
    search_listings,
    suggest_outfit,
    create_fit_card,
    compare_price,
    get_trending_styles,
    _size_matches,
)
from utils.data_loader import get_example_wardrobe, get_empty_wardrobe

NEEDS_KEY = pytest.mark.skipif(
    not (os.environ.get("GROQ_API_KEY") or "").strip()
    or os.environ.get("GROQ_API_KEY") == "your_key_here",
    reason="GROQ_API_KEY not set — skipping live LLM tests",
)


# ── search_listings (no API) ──────────────────────────────────────────────────

def test_search_returns_results():
    results = search_listings("vintage graphic tee", size=None, max_price=50)
    assert isinstance(results, list)
    assert len(results) > 0
    assert all("price" in item and "title" in item for item in results)


def test_search_empty_results():
    # Nothing under $5 exists (cheapest listing is $12) → guaranteed empty.
    results = search_listings("designer ballgown", size="XXS", max_price=5)
    assert results == []  # empty list, no exception


def test_search_price_filter():
    results = search_listings("jacket", size=None, max_price=40)
    assert all(item["price"] <= 40 for item in results)


def test_search_relevance_ranking():
    # The top hit for a graphic-tee query should actually be a tee, not a hoodie.
    results = search_listings("graphic tee", size=None, max_price=None)
    assert "tee" in results[0]["title"].lower()


# ── size matching is token-aware (the 'S' vs 'US 7' gotcha) ────────────────────

def test_size_match_basic():
    assert _size_matches("M", "S/M")
    assert _size_matches("M", "M/L")
    assert _size_matches("XL", "XL (oversized)")
    assert _size_matches("W30", "W30 L30")


def test_size_match_universal_and_none():
    assert _size_matches("S", "One Size")           # universal sizes pass
    assert _size_matches("M", "One Size (adjustable)")
    assert _size_matches(None, "US 7")              # no filter → always matches


def test_size_match_no_substring_false_positive():
    assert not _size_matches("S", "US 7")           # 'S' must NOT match 'US 7'
    assert not _size_matches("M", "US 8")
    assert not _size_matches("L", "S")


def test_search_size_filter_excludes_shoes():
    # Filtering by alpha size 'S' should never return US-numbered shoe sizes.
    results = search_listings("", size="S", max_price=None)
    assert all(not item["size"].lower().startswith("us") for item in results)


# ── compare_price (no API) ─────────────────────────────────────────────────────

def test_compare_price_returns_verdict():
    item = search_listings("graphic tee", size=None, max_price=None)[0]
    result = compare_price(item)
    assert result["verdict"] in {"great deal", "fair", "a bit high"}
    assert result["n_comparables"] >= 2
    assert result["comparable_median"] is not None


def test_compare_price_not_enough_data():
    fake = {"id": "x", "category": "hats", "price": 10.0}
    result = compare_price(fake, listings=[])
    assert result["verdict"] == "not enough data"
    assert result["n_comparables"] == 0


# ── get_trending_styles (no API) ───────────────────────────────────────────────

def test_trending_returns_tags():
    result = get_trending_styles()
    assert len(result["trending"]) > 0
    tag, count = result["trending"][0]
    assert isinstance(tag, str) and count > 0


def test_trending_unknown_size_falls_back():
    result = get_trending_styles(size="XXXS")
    assert len(result["trending"]) > 0          # falls back to catalog-wide
    assert "catalog-wide" in result["note"]


# ── create_fit_card empty guard (no API) ───────────────────────────────────────

def test_create_fit_card_empty_outfit_guard():
    item = search_listings("graphic tee", size=None, max_price=None)[0]
    msg = create_fit_card("   ", item)            # whitespace-only
    assert isinstance(msg, str)
    assert msg.startswith("⚠️")                   # descriptive error, not an exception


# ── LLM tools (need a real key) ────────────────────────────────────────────────

@NEEDS_KEY
def test_suggest_outfit_example_wardrobe():
    item = search_listings("graphic tee", size=None, max_price=None)[0]
    out = suggest_outfit(item, get_example_wardrobe())
    assert isinstance(out, str) and len(out.strip()) > 0


@NEEDS_KEY
def test_suggest_outfit_empty_wardrobe():
    item = search_listings("graphic tee", size=None, max_price=None)[0]
    out = suggest_outfit(item, get_empty_wardrobe())
    assert isinstance(out, str) and len(out.strip()) > 0   # general advice, not empty


@NEEDS_KEY
def test_create_fit_card_varies():
    item = search_listings("graphic tee", size=None, max_price=None)[0]
    outfit = "Pair with baggy jeans and chunky sneakers."
    a = create_fit_card(outfit, item)
    b = create_fit_card(outfit, item)
    assert a.strip() and b.strip()
    assert a.strip() != b.strip()                 # high temperature → varied output
