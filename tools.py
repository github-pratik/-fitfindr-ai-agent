"""
tools.py

The FitFindr tools. Each is a standalone function that can be called and tested
independently before being wired into the agent loop (agent.py).

Required tools:
    search_listings(description, size, max_price)  → list[dict]
    suggest_outfit(new_item, wardrobe)              → str
    create_fit_card(outfit, new_item)               → str

Stretch tools:
    compare_price(item, listings)                   → dict   (price comparison)
    get_trending_styles(size, top_n)                → dict   (trend awareness)

The LLM tools use Groq's llama-3.3-70b-versatile. Every LLM call is wrapped so a
missing key or network error returns a friendly string instead of crashing the
agent.
"""

import os
import re
import statistics
from collections import Counter

from dotenv import load_dotenv
from groq import Groq

from utils.data_loader import load_listings

load_dotenv()

GROQ_MODEL = "llama-3.3-70b-versatile"

# Words that carry no search signal — stripped before keyword scoring so noise
# words in a query ("looking for a ...") don't create spurious matches.
_STOPWORDS = {
    "a", "an", "the", "for", "and", "or", "to", "in", "of", "my", "i", "im",
    "with", "looking", "want", "need", "some", "that", "this", "what", "out",
    "there", "how", "would", "style", "it", "is", "are", "me", "please", "find",
    "show", "under", "over", "below", "above", "max", "around", "about",
}

# Sizes that fit anyone — these listings always pass the size filter.
_UNIVERSAL_SIZE_MARKERS = ("one size", "adjustable")

_CONDITION_RANK = {"excellent": 0, "good": 1, "fair": 2}


# ── Groq client ───────────────────────────────────────────────────────────────

def _get_groq_client():
    """Initialize and return a Groq client using GROQ_API_KEY from .env.

    Raises ValueError (caught by the LLM tools) if the key is missing or is
    still the placeholder from .env.example.
    """
    api_key = (os.environ.get("GROQ_API_KEY") or "").strip()
    if not api_key or api_key == "your_key_here":
        raise ValueError(
            "GROQ_API_KEY not set. Add your free key to a .env file in the "
            "project root (get one at https://console.groq.com)."
        )
    return Groq(api_key=api_key)


# ── shared helpers ──────────────────────────────────────────────────────────

def _tokenize(text: str) -> list[str]:
    """Lowercase word/number tokens, e.g. 'Vintage Tee!' -> ['vintage', 'tee']."""
    return re.findall(r"[a-z0-9]+", (text or "").lower())


def _size_matches(query_size: str, listing_size: str, include_universal: bool = True) -> bool:
    """Token-aware, case-insensitive size match.

    The listing size is split on '/', whitespace and parentheses, then the query
    must equal one of the resulting tokens. This avoids substring false positives
    like size 'S' matching 'US 7'.

    `include_universal` (default True): treat 'One Size' / 'Adjustable' listings
    as matching any size — correct for SEARCH (a one-size scarf fits anyone). Set
    False for a specific-size *trend tally*, where one-size items shouldn't pad
    the count for an otherwise-unstocked size.
    """
    if not query_size:
        return True
    ls = (listing_size or "").lower()
    if include_universal and any(marker in ls for marker in _UNIVERSAL_SIZE_MARKERS):
        return True
    tokens = [t for t in re.split(r"[\s/()]+", ls) if t]
    return query_size.strip().lower() in tokens


def _format_item(item: dict) -> str:
    """One-line description of a listing for use inside an LLM prompt."""
    tags = ", ".join(item.get("style_tags", []) or [])
    colors = ", ".join(item.get("colors", []) or [])
    brand = item.get("brand") or "unbranded"
    return (
        f"{item.get('title', 'Unknown item')} — ${item.get('price', 0):.0f} on "
        f"{item.get('platform', 'a resale app')}, {item.get('condition', 'unknown')} "
        f"condition, size {item.get('size', 'n/a')}, {brand}, colors: {colors}. "
        f"{item.get('description', '')} Style tags: {tags}."
    )


# ── Tool 1: search_listings ───────────────────────────────────────────────────

def search_listings(
    description: str,
    size: str | None = None,
    max_price: float | None = None,
) -> list[dict]:
    """
    Search the mock listings dataset for items matching the description,
    optional size, and optional price ceiling.

    Args:
        description: Keywords describing what the user is looking for
                     (e.g., "vintage graphic tee").
        size:        Size string to filter by, or None to skip size filtering.
                     Matching is case-insensitive and token-aware
                     (e.g., "M" matches "S/M" but "S" does NOT match "US 7").
        max_price:   Maximum price (inclusive), or None to skip price filtering.

    Returns:
        A list of matching listing dicts, sorted by relevance (best match first).
        Returns an empty list if nothing matches — does NOT raise an exception.

    Each listing dict has: id, title, description, category, style_tags (list),
    size, condition, price (float), colors (list), brand, platform.
    """
    listings = load_listings()
    query_tokens = [t for t in _tokenize(description) if t not in _STOPWORDS]

    scored = []
    for item in listings:
        # 1. hard filters
        if max_price is not None and item.get("price", 0) > max_price:
            continue
        if size is not None and not _size_matches(size, item.get("size", "")):
            continue

        # 2. keyword relevance score — title and style tags weighted highest
        title_tokens = set(_tokenize(item.get("title", "")))
        tag_tokens = set(_tokenize(" ".join(item.get("style_tags", []) or [])))
        body_tokens = set(_tokenize(" ".join([
            item.get("description", ""),
            item.get("category", ""),
            " ".join(item.get("colors", []) or []),
            item.get("brand") or "",
        ])))
        score = 0
        for tok in query_tokens:
            if tok in title_tokens:
                score += 3
            if tok in tag_tokens:
                score += 2
            if tok in body_tokens:
                score += 1

        # With no usable keywords, fall back to "everything that passed filters".
        if score > 0 or not query_tokens:
            scored.append((score, item))

    # 3. best match first; tie-break by condition then lower price
    scored.sort(key=lambda s: (
        -s[0],
        _CONDITION_RANK.get(s[1].get("condition"), 3),
        s[1].get("price", 0),
    ))
    return [item for _, item in scored]


# ── Tool 2: suggest_outfit ────────────────────────────────────────────────────

def suggest_outfit(new_item: dict, wardrobe: dict) -> str:
    """
    Given a thrifted item and the user's wardrobe, suggest 1–2 complete outfits.

    Args:
        new_item: A listing dict (the item the user is considering buying).
        wardrobe: A wardrobe dict with an 'items' key. May be empty — handled.

    Returns:
        A non-empty string with outfit suggestions. With an empty wardrobe it
        returns general styling advice for the item alone. Never raises.
    """
    items = (wardrobe or {}).get("items", []) or []
    item_line = _format_item(new_item or {})

    system = (
        "You are FitFindr's personal stylist. You give warm, specific, wearable "
        "outfit advice for secondhand fashion. Be concrete about how to wear "
        "pieces (tuck, cuff, layer), keep it to a short paragraph, no markdown."
    )
    if items:
        wardrobe_lines = "\n".join(
            f"- {w.get('name', 'item')} ({w.get('category', '')}; "
            f"{', '.join(w.get('colors', []) or [])}; "
            f"{', '.join(w.get('style_tags', []) or [])})"
            for w in items
        )
        user = (
            f"New thrifted find:\n{item_line}\n\n"
            f"The user's existing wardrobe:\n{wardrobe_lines}\n\n"
            "Suggest 1–2 complete outfits that pair the new find with SPECIFIC "
            "pieces named from their wardrobe. Mention each piece by name and add "
            "a concrete styling tip."
        )
    else:
        user = (
            f"New thrifted find:\n{item_line}\n\n"
            "The user hasn't entered a wardrobe yet, so give GENERAL styling "
            "advice for this item alone: what kinds of pieces pair well with it, "
            "the vibe/aesthetic it suits, and how to wear it. Keep it actionable."
        )

    try:
        client = _get_groq_client()
        resp = client.chat.completions.create(
            model=GROQ_MODEL,
            messages=[{"role": "system", "content": system},
                      {"role": "user", "content": user}],
            temperature=0.7,
        )
        return resp.choices[0].message.content.strip()
    except ValueError as e:                       # missing/placeholder API key
        return f"⚠️ Styling unavailable — {e}"
    except Exception as e:                         # network / API error
        return (
            "⚠️ Couldn't reach the styling model right now, so here's a safe bet: "
            f"build the look around the {new_item.get('title', 'piece')} and keep "
            f"the rest neutral. (Technical detail: {e})"
        )


# ── Tool 3: create_fit_card ───────────────────────────────────────────────────

def create_fit_card(outfit: str, new_item: dict) -> str:
    """
    Generate a short, shareable outfit caption for the thrifted find.

    Args:
        outfit:   The outfit suggestion string from suggest_outfit().
        new_item: The listing dict for the thrifted item.

    Returns:
        A 2–4 sentence caption. If `outfit` is empty/whitespace, returns a
        descriptive error string — does NOT raise. Uses a high temperature so
        captions vary across different inputs.
    """
    if not outfit or not outfit.strip():
        return ("⚠️ Can't write a fit card without an outfit suggestion to base "
                "it on. Run suggest_outfit first.")

    item = new_item or {}
    system = (
        "You write short, authentic outfit captions for Instagram/TikTok OOTD "
        "posts. Casual lowercase-ish voice, a little personality, 1–2 emoji max. "
        "Sound like a real person who thrifted something they love — NOT a product "
        "description. 2–4 sentences."
    )
    user = (
        f"Item: {item.get('title', 'this piece')}, ${item.get('price', 0):.0f}, "
        f"found on {item.get('platform', 'a resale app')}.\n"
        f"Outfit idea: {outfit}\n\n"
        "Write the caption. Mention the item name, price, and platform once each, "
        "naturally, and capture the outfit's vibe in specific terms."
    )
    try:
        client = _get_groq_client()
        resp = client.chat.completions.create(
            model=GROQ_MODEL,
            messages=[{"role": "system", "content": system},
                      {"role": "user", "content": user}],
            temperature=0.95,
        )
        return resp.choices[0].message.content.strip()
    except ValueError as e:
        return f"⚠️ Fit-card generator unavailable — {e}"
    except Exception as e:
        return (
            f"thrifted this {item.get('title', 'find')} for "
            f"${item.get('price', 0):.0f} on {item.get('platform', 'depop')} 🛍️ "
            f"(auto-caption was offline — technical detail: {e})"
        )


# ── Tool 4 (stretch): compare_price ───────────────────────────────────────────

def compare_price(item: dict, listings: list[dict] | None = None) -> dict:
    """
    Estimate whether `item`'s price is fair vs. comparable same-category listings.

    Args:
        item:     The listing dict to evaluate.
        listings: Comparable pool; defaults to the full dataset.

    Returns:
        A dict: {verdict, item_price, comparable_median, n_comparables, explanation}.
        verdict is one of: "great deal", "fair", "a bit high", "not enough data".
        Never raises.
    """
    listings = listings if listings is not None else load_listings()
    category = item.get("category")
    price = float(item.get("price", 0) or 0)

    comps = [
        float(l["price"]) for l in listings
        if l.get("category") == category and l.get("id") != item.get("id")
        and l.get("price") is not None
    ]

    if len(comps) < 2:
        return {
            "verdict": "not enough data",
            "item_price": price,
            "comparable_median": None,
            "n_comparables": len(comps),
            "explanation": (
                f"Only {len(comps)} comparable '{category}' listing(s) to judge "
                "against — not enough to call the price."
            ),
        }

    median = statistics.median(comps)
    if price <= median * 0.85:
        verdict = "great deal"
    elif price >= median * 1.15:
        verdict = "a bit high"
    else:
        verdict = "fair"

    return {
        "verdict": verdict,
        "item_price": price,
        "comparable_median": round(median, 2),
        "n_comparables": len(comps),
        "explanation": (
            f"${price:.0f} vs a median of ${median:.0f} across {len(comps)} other "
            f"'{category}' listings → {verdict}."
        ),
    }


# ── Tool 5 (stretch): get_trending_styles ─────────────────────────────────────

def get_trending_styles(size: str | None = None, top_n: int = 5) -> dict:
    """
    Surface the most common style tags in the catalog (optionally for a size) as
    a stand-in 'what's trending' signal.

    NOTE: Real fashion-platform APIs block automated access, so 'trending' here is
    derived from the FitFindr catalog rather than a live feed (see README).

    Args:
        size:  Restrict the tally to listings matching this size, or None for all.
        top_n: Number of trending tags to return.

    Returns:
        A dict: {trending: [(tag, count), ...], size, note}. Never raises.
    """
    listings = load_listings()
    # Exclude 'one size' freebies from a specific-size tally so an unstocked size
    # genuinely falls back to catalog-wide trends.
    pool = [l for l in listings
            if size is None or _size_matches(size, l.get("size", ""), include_universal=False)]

    if not pool:
        pool = listings
        note = f"No listings found in size {size}; showing catalog-wide trends instead."
    elif size:
        note = f"Trending in size {size}."
    else:
        note = "Trending across the catalog."

    counter = Counter(tag for l in pool for tag in (l.get("style_tags") or []))
    return {
        "trending": counter.most_common(top_n),
        "size": size,
        "note": note + " (Derived from the FitFindr catalog as a stand-in for a live trend feed.)",
    }


# ── quick manual smoke test ───────────────────────────────────────────────────

if __name__ == "__main__":
    hits = search_listings("vintage graphic tee", size=None, max_price=30.0)
    print(f"search_listings('vintage graphic tee', max_price=30) → {len(hits)} hits")
    for h in hits[:3]:
        print(f"   {h['title']} — ${h['price']} ({h['platform']})")
    if hits:
        print("\ncompare_price(top hit) →", compare_price(hits[0])["explanation"])
    print("\nget_trending_styles() →", get_trending_styles()["trending"])
    print("\nempty search →", search_listings("designer ballgown", size="XXS", max_price=5))
