"""
agent.py

The FitFindr planning loop. Orchestrates the tools in response to a natural
language user query, passing state between them via a session dict.

Usage:
    from agent import run_agent
    from utils.data_loader import get_example_wardrobe

    result = run_agent(
        query="vintage graphic tee under $30, size M",
        wardrobe=get_example_wardrobe(),
    )
    print(result["fit_card"])
    print(result["error"])   # None on success
"""

import re

from tools import (
    search_listings,
    suggest_outfit,
    create_fit_card,
    compare_price,
    get_trending_styles,
)


# ── session state ─────────────────────────────────────────────────────────────

def _new_session(query: str, wardrobe: dict) -> dict:
    """Initialize a fresh session dict — the single source of truth for one run."""
    return {
        "query": query,              # original user query
        "parsed": {},                # extracted description / size / max_price + flags
        "search_results": [],        # list of matching listing dicts
        "adjustments": [],           # filters the loop relaxed to find a match (stretch)
        "selected_item": None,       # top result, passed into the downstream tools
        "wardrobe": wardrobe,        # user's wardrobe dict
        "price_assessment": None,    # dict from compare_price (stretch)
        "outfit_suggestion": None,   # string returned by suggest_outfit
        "fit_card": None,            # string returned by create_fit_card
        "trending": None,            # dict from get_trending_styles (stretch / fallback)
        "error": None,               # set if the interaction ended early
    }


# ── query parsing (rule-based — see planning.md for rationale) ──────────────────

# Phrases that introduce wardrobe context rather than the item being searched —
# everything from here on is dropped so it doesn't pollute the item keywords.
_WARDROBE_CONTEXT = re.compile(
    r"\bi(?:'m| am|'ve| have)?\s*(?:mostly |usually |normally |often |always |typically |really )?"
    r"(?:wear|wearing|have|own|pair|like|love|live in|style)\b"
    r"|\bwhat'?s out there\b|\bhow (?:would|do|should) i\b|\bmy (?:wardrobe|closet|style)\b",
    re.IGNORECASE,
)


def _parse_query(query: str) -> dict:
    """Extract {description, size, max_price} + intent flags from a free-text query."""
    q = query.lower()

    # price ceiling: "under $30", "max 30", "<$30", "$30", "30 bucks"
    price = None
    m = re.search(r"(?:under|below|less than|cheaper than|max|maximum|up to|<)\s*\$?\s*(\d+(?:\.\d+)?)", q)
    if not m:
        m = re.search(r"\$\s*(\d+(?:\.\d+)?)", q)
    if not m:
        m = re.search(r"(\d+(?:\.\d+)?)\s*(?:dollars|bucks|usd)\b", q)
    if m:
        price = float(m.group(1))

    # size: "size M", "size 8", "size US 8.5", or a standalone XS/XL/XXL/XXS
    size = None
    sm = re.search(r"\bsize\s+(?:us\s*)?([a-z]{1,4}|\d+(?:\.\d+)?)", q)
    if sm:
        size = sm.group(1).upper()
    else:
        sm2 = re.search(r"\b(xxs|xs|xl|xxl)\b", q)
        if sm2:
            size = sm2.group(1).upper()

    # description: drop wardrobe-context clauses, then strip size/price fragments
    desc = _WARDROBE_CONTEXT.split(query)[0]
    desc = re.sub(r"\bsize\s+(?:us\s*)?[\w.]+", " ", desc, flags=re.IGNORECASE)
    desc = re.sub(r"(?:under|below|less than|cheaper than|max|maximum|up to|<)\s*\$?\s*\d+(?:\.\d+)?", " ", desc, flags=re.IGNORECASE)
    desc = re.sub(r"\$\s*\d+(?:\.\d+)?", " ", desc)
    desc = re.sub(r"\d+(?:\.\d+)?\s*(?:dollars|bucks|usd)\b", " ", desc, flags=re.IGNORECASE)
    desc = re.sub(r"\s+", " ", desc).strip(" .,")

    return {
        "description": desc,
        "size": size,
        "max_price": price,
        "mentions_trending": any(w in q for w in ("trending", "popular", "in style", "what's in", "whats in", "trend")),
        "asks_price": any(w in q for w in ("good price", "fair price", "worth it", "good deal", "overpriced", "a steal")),
    }


# ── planning loop ─────────────────────────────────────────────────────────────

def run_agent(query: str, wardrobe: dict, remember: bool = True) -> dict:
    """
    Run the FitFindr planning loop for one interaction and return the session dict.

    The loop is conditional: it branches on what search_listings returns and only
    calls the downstream tools when there is a real item to work with.

    Args:
        query:    Natural language user request.
        wardrobe: User's wardrobe dict (get_example_wardrobe / get_empty_wardrobe
                  / a saved profile wardrobe).
        remember: If True, persist style preferences to the profile (stretch).

    Returns:
        The session dict. Check session["error"] first — if set, the run ended
        early and outfit_suggestion / fit_card are None.
    """
    session = _new_session(query, wardrobe)

    # Step 2 — parse the query into tool arguments.
    parsed = _parse_query(query)
    session["parsed"] = parsed
    desc, size, max_price = parsed["description"], parsed["size"], parsed["max_price"]

    # Step 3 — search, with retry/fallback (stretch) before giving up.
    results = search_listings(desc, size, max_price)
    relaxed_size = relaxed_price = False
    if not results and size is not None:
        cand = search_listings(desc, None, max_price)
        if cand:
            results, relaxed_size = cand, True
    if not results and max_price is not None:
        cand = search_listings(desc, None, None)
        if cand:
            results = cand
            relaxed_price = True
            relaxed_size = relaxed_size or size is not None

    session["search_results"] = results
    adjustments = []
    if relaxed_size:
        adjustments.append(f"the size filter ({size})")
    if relaxed_price:
        adjustments.append(f"the ${max_price:.0f} price cap")
    session["adjustments"] = adjustments

    # Branch: still nothing → surface trending alternatives and STOP (no downstream).
    if not results:
        trending = get_trending_styles(size)
        session["trending"] = trending
        tags = ", ".join(tag for tag, _ in trending["trending"][:3])
        wanted = desc.strip() or query.strip()
        bits = [f'No listings matched "{wanted}"']
        if size:
            bits.append(f"in size {size}")
        if max_price:
            bits.append(f"under ${max_price:.0f}")
        msg = " ".join(bits) + ". I also tried loosening your size and price filters with no luck. "
        msg += (f"Right now the catalog is trending toward: {tags} — try one of those, a broader "
                "description, or a higher price." if tags else
                "Try a broader description or a higher price.")
        session["error"] = msg
        return session

    # Step 4 — select the top match (flows into every downstream tool).
    item = results[0]
    session["selected_item"] = item

    # Step 5 — is the price fair? (stretch, deterministic)
    session["price_assessment"] = compare_price(item)

    # Step 6 — outfit suggestion against the wardrobe.
    session["outfit_suggestion"] = suggest_outfit(item, wardrobe)

    # Step 7 — shareable fit card from the outfit + item.
    session["fit_card"] = create_fit_card(session["outfit_suggestion"], item)

    # Step 8 — remember preferences across sessions (stretch; best-effort).
    if remember:
        try:
            from profile_store import record_run
            record_run(parsed, item)
        except Exception:
            pass  # memory is a nicety; never let it break the interaction

    return session


# ── CLI test ──────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    from utils.data_loader import get_example_wardrobe, get_empty_wardrobe

    print("=== Happy path: graphic tee ===\n")
    session = run_agent(
        query="looking for a vintage graphic tee under $30",
        wardrobe=get_example_wardrobe(),
    )
    if session["error"]:
        print(f"Error: {session['error']}")
    else:
        print(f"Parsed: {session['parsed']}")
        print(f"Found: {session['selected_item']['title']} (${session['selected_item']['price']})")
        print(f"Price check: {session['price_assessment']['explanation']}")
        print(f"\nOutfit: {session['outfit_suggestion']}")
        print(f"\nFit card: {session['fit_card']}")

    print("\n\n=== No-results path ===\n")
    session2 = run_agent(
        query="designer ballgown size XXS under $5",
        wardrobe=get_example_wardrobe(),
    )
    print(f"Error message: {session2['error']}")
    print(f"fit_card is None? {session2['fit_card'] is None}")
