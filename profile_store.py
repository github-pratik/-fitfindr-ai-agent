"""
profile_store.py  (stretch feature: style-profile memory)

Persists a user's style profile to data/user_profile.json so preferences survive
across sessions. The profile holds:
    saved_wardrobe   — a wardrobe dict the user chose to keep ("My saved profile")
    preferred_sizes  — {size: count} accumulated from past searches
    favorite_styles  — {style_tag: count} accumulated from items they searched up
    searches         — total interactions

Named profile_store (not "profile") on purpose — `profile` is a Python stdlib
module and importing it here would shadow it.
"""
import json
import os

_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "user_profile.json")

_DEFAULT = {
    "saved_wardrobe": {"items": []},
    "preferred_sizes": {},
    "favorite_styles": {},
    "searches": 0,
}


def load_profile() -> dict:
    """Load the profile from disk, returning sane defaults if absent/corrupt."""
    if os.path.exists(_PATH):
        try:
            with open(_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            return {**_DEFAULT, **data}
        except (json.JSONDecodeError, OSError):
            pass  # fall through to defaults on a corrupt/unreadable file
    return json.loads(json.dumps(_DEFAULT))  # deep copy of defaults


def save_profile(profile: dict) -> None:
    os.makedirs(os.path.dirname(_PATH), exist_ok=True)
    with open(_PATH, "w", encoding="utf-8") as f:
        json.dump(profile, f, indent=2)


def record_run(parsed: dict, selected_item: dict) -> dict:
    """After a successful search, accumulate the user's size + style preferences."""
    p = load_profile()
    p["searches"] = p.get("searches", 0) + 1
    size = (parsed or {}).get("size")
    if size:
        p["preferred_sizes"][size] = p["preferred_sizes"].get(size, 0) + 1
    for tag in (selected_item or {}).get("style_tags", []) or []:
        p["favorite_styles"][tag] = p["favorite_styles"].get(tag, 0) + 1
    save_profile(p)
    return p


def save_wardrobe(wardrobe: dict) -> dict:
    """Remember a wardrobe so the user doesn't have to re-describe it next time."""
    p = load_profile()
    p["saved_wardrobe"] = wardrobe or {"items": []}
    save_profile(p)
    return p


def get_saved_wardrobe() -> dict:
    """Return the saved wardrobe (or an empty one if nothing saved yet)."""
    return load_profile().get("saved_wardrobe") or {"items": []}


def profile_summary() -> str:
    """One-line, human-readable summary of what FitFindr remembers about the user."""
    p = load_profile()
    if not p.get("searches"):
        return "👤 No saved profile yet — your size and style picks will be remembered here."
    top_size = max(p["preferred_sizes"], key=p["preferred_sizes"].get) if p["preferred_sizes"] else "—"
    styles = sorted(p["favorite_styles"], key=p["favorite_styles"].get, reverse=True)[:3]
    style_str = ", ".join(styles) if styles else "—"
    saved = len((p.get("saved_wardrobe") or {}).get("items", []))
    return (
        f"👤 Remembered across {p['searches']} search(es): prefers size {top_size}; "
        f"likes {style_str}; saved wardrobe has {saved} item(s)."
    )
