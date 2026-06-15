"""
Planning-loop tests — run with:  pytest tests/ -v

These assert the loop's structural behavior (parsing, branching, state passing).
They pass with or without a GROQ_API_KEY: the LLM tools degrade to friendly
strings when no key is present, so the session shape is unchanged. remember=False
keeps tests from writing the on-disk profile.
"""
from agent import run_agent, _parse_query
from utils.data_loader import get_example_wardrobe


# ── query parsing ──────────────────────────────────────────────────────────────

def test_parse_price_and_size():
    p = _parse_query("vintage graphic tee under $30, size M")
    assert p["max_price"] == 30.0
    assert p["size"] == "M"
    assert "tee" in p["description"].lower()


def test_parse_strips_wardrobe_context():
    # "I mostly wear baggy jeans..." describes the wardrobe, not the item — it must
    # not leak into the item search description.
    p = _parse_query("graphic tee. I mostly wear baggy jeans and chunky sneakers")
    assert "tee" in p["description"].lower()
    assert "jeans" not in p["description"].lower()
    assert "sneakers" not in p["description"].lower()


# ── planning loop branches ──────────────────────────────────────────────────────

def test_happy_path_populates_session():
    s = run_agent("vintage graphic tee under $30", get_example_wardrobe(), remember=False)
    assert s["error"] is None
    assert s["selected_item"] is not None
    assert "tee" in s["selected_item"]["title"].lower()
    assert isinstance(s["outfit_suggestion"], str) and s["outfit_suggestion"].strip()
    assert isinstance(s["fit_card"], str) and s["fit_card"].strip()
    assert s["price_assessment"]["verdict"] in {"great deal", "fair", "a bit high", "not enough data"}


def test_no_results_branch_stops_early():
    # The decisive branch: empty search must NOT call the downstream tools.
    s = run_agent("designer ballgown size XXS under $5", get_example_wardrobe(), remember=False)
    assert s["error"] is not None
    assert s["selected_item"] is None
    assert s["outfit_suggestion"] is None     # suggest_outfit was never called
    assert s["fit_card"] is None
    assert s["trending"] is not None          # fallback trending suggestions populated


def test_retry_relaxes_filters():
    # Chelsea boots cost more than $20, so the loop should relax the price cap
    # rather than dead-end.
    s = run_agent("suede chelsea boots under $20", get_example_wardrobe(), remember=False)
    assert s["selected_item"] is not None
    assert s["adjustments"]                   # at least one filter was relaxed
    assert s["error"] is None
