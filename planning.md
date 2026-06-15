# FitFindr — planning.md

> Complete this document before writing any implementation code.
> Your spec and agent diagram are what you'll use to direct AI tools (Claude, Copilot, etc.) to generate your implementation — the more specific they are, the more useful the generated code will be.
> Your planning.md will be reviewed as part of your submission.
> Update it before starting any stretch features.

<!-- PRATIK — write this 2–3 sentence summary in your own words (Milestone 1 asks for it):
     what FitFindr does, what triggers each tool, and what happens when something fails. -->
**What FitFindr does (in brief):** FitFindr takes one natural-language thrifting request and orchestrates a chain of tools — it *searches* a mock secondhand catalog for matching listings, *checks* whether the top find is fairly priced, *suggests* how to wear it with the user's existing wardrobe, and *writes* a shareable "fit card" caption. A planning loop decides the order and reacts to what each tool returns: if the search comes back empty it loosens the filters and retries (and surfaces what's trending) instead of pushing empty data downstream.

---

## Tools

This agent uses **5 tools** — the 3 required, plus 2 stretch tools (price comparison and trend awareness).

### Tool 1: search_listings

**What it does:**
Searches the 40-item mock listings dataset for pieces matching a free-text description, narrowing by an optional size and price ceiling, and ranks the matches by keyword relevance. This is the entry point of every interaction — nothing downstream runs without a match.

**Input parameters:**
- `description` (str): free-text keywords describing the item, e.g. `"vintage graphic tee"`. Tokenized and matched against each listing's title, description, style tags, category, colors, and brand.
- `size` (str | None): a size to filter by, e.g. `"M"`, `"US 8"`, `"W30"`. Matching is **case-insensitive and token-aware** (the listing's size string is uppercased and split on `/`, whitespace, and parentheses; the query matches if it equals any token). Listings whose size is `One Size` / `Oversized` / `Adjustable` always pass. `None` skips the size filter.
- `max_price` (float | None): inclusive price ceiling. `None` skips the price filter.

**What it returns:**
A `list[dict]` of full listing dicts, best match first. Each dict has: `id, title, description, category, style_tags (list), size, condition, price (float), colors (list), brand (str|None), platform`. Listings with zero keyword overlap are dropped. Ties break by condition (excellent → good → fair), then lower price. Returns `[]` when nothing matches.

**What happens if it fails or returns nothing:**
It returns an empty list — it never raises. The **planning loop** owns recovery: it retries with the size filter removed, then with the price ceiling removed (recording what it relaxed), and only if all retries are still empty does it stop with a helpful message plus trending suggestions. It never calls `suggest_outfit` on empty input.

---

### Tool 2: suggest_outfit

**What it does:**
Given the selected listing and the user's wardrobe, asks the LLM (Groq `llama-3.3-70b-versatile`) to propose 1–2 complete outfits that pair the new piece with items the user already owns, plus concrete styling tips.

**Input parameters:**
- `new_item` (dict): the listing dict selected by the planning loop (the item being considered).
- `wardrobe` (dict): a wardrobe dict with an `"items"` key — a list of items, each with `name, category, colors, style_tags, notes`. May be empty.

**What it returns:**
A non-empty `str`. With a populated wardrobe it names specific owned pieces (e.g. "your baggy dark-wash jeans + chunky sneakers"). With an empty wardrobe it returns general styling advice for the item alone (what kinds of pieces pair well, the vibe it suits).

**What happens if it fails or returns nothing:**
Empty wardrobe is handled explicitly (general advice — never empty). If the LLM call errors (no API key / network), it catches the exception and returns a friendly fallback string rather than crashing the agent.

---

### Tool 3: create_fit_card

**What it does:**
Turns the outfit suggestion into a short, casual, shareable caption — the kind of thing you'd post under an OOTD photo — using a higher LLM temperature so each card reads differently.

**Input parameters:**
- `outfit` (str): the outfit-suggestion text returned by `suggest_outfit`.
- `new_item` (dict): the selected listing dict, so the caption can name the item, price, and platform.

**What it returns:**
A 2–4 sentence `str` caption that mentions the item name, price, and platform once each, captures the outfit's vibe in specific terms, and sounds like a real post (not a product description).

**What happens if it fails or returns nothing:**
If `outfit` is empty or whitespace-only, it returns a descriptive error string (it does **not** raise). LLM call errors are caught and returned as a friendly fallback string.

---

### Additional Tools

### Tool 4: compare_price *(stretch — price comparison)*

**What it does:**
Estimates whether a listing's price is fair by comparing it against same-category listings in the dataset. No LLM — pure arithmetic, so it's deterministic and easy to test.

**Input parameters:**
- `item` (dict): the listing dict to evaluate.
- `listings` (list[dict] | None): comparable pool; defaults to the full dataset via `load_listings()`.

**What it returns:**
A `dict`: `{"verdict": "great deal" | "fair" | "a bit high", "item_price": float, "comparable_median": float, "n_comparables": int, "explanation": str}`. Verdict is set by comparing the item's price to the median of its category (≥15% below → great deal; ≥15% above → a bit high; otherwise fair).

**What happens if it fails or returns nothing:**
If fewer than 2 comparable listings exist, it returns `verdict="not enough data"` with an honest explanation instead of dividing by a tiny/empty sample.

### Tool 5: get_trending_styles *(stretch — trend awareness)*

**What it does:**
Surfaces the most common style tags in the catalog (optionally restricted to the user's size) as a stand-in "what's trending in your size" signal. Used by the planning loop to give the user something actionable when a search dead-ends.

**Input parameters:**
- `size` (str | None): if given, only listings matching that size feed the tally.
- `top_n` (int): how many trending tags to return (default 5).

**What it returns:**
A `dict`: `{"trending": [(tag, count), ...], "size": size, "note": str}`.

**What happens if it fails or returns nothing:**
If the size slice is empty it falls back to global trending tags and says so in `note`. (Honest framing: real fashion-platform APIs block automated access, so "trending" is derived from the FitFindr catalog — documented in the README.)

---

## Planning Loop

**How does the agent decide which tool to call next?** It is a linear loop whose branches are driven by what `search_listings` returns — it does **not** call every tool unconditionally.

1. **Initialize** a `session` dict (the single source of truth).
2. **Parse** the query into `description`, `size`, `max_price` using rules (regex for `under/below/max $N` and bare `$N`; size matched against a known-size vocabulary; the leftover words become the description). *Rule-based was chosen over LLM parsing because it's deterministic, unit-testable, and adds no API call or failure mode.* Store in `session["parsed"]`.
3. **Search:** call `search_listings(description, size, max_price)`; store in `session["search_results"]`.
   - **If empty → recover, don't proceed:**
     a. retry without the size filter → record `"relaxed size filter"`;
     b. still empty → retry without the price ceiling → record `"relaxed price ceiling"`;
     c. still empty → call `get_trending_styles(size)`, set `session["error"]` to a message that says what was tried and suggests trending styles, and **return the session early**. `suggest_outfit` / `create_fit_card` are never reached.
   - If a retry succeeded, store what was relaxed in `session["adjustments"]` so the UI can tell the user.
4. **Select** the top match: `session["selected_item"] = results[0]`.
5. **Price check:** `session["price_assessment"] = compare_price(selected_item)`.
6. **Suggest outfit:** `session["outfit_suggestion"] = suggest_outfit(selected_item, session["wardrobe"])`.
7. **Fit card:** `session["fit_card"] = create_fit_card(outfit_suggestion, selected_item)`.
8. **Remember:** update the on-disk style profile with this query's size/style tags (stretch).
9. **Return** the session.

The loop "knows it's done" when it either returns early with an error or reaches step 9 with a populated `fit_card`. The decisive branch — empty search vs. matches — is what makes behavior change with input rather than running a fixed script.

---

## State Management

**How does information flow between tools?** Through one `session` dict created per interaction (defined in `agent.py:_new_session`). Each tool's output is written to a named key and read by the next step; the user never re-enters anything and no values are hardcoded between steps.

Tracked keys:
- `query` — the raw user request.
- `parsed` — `{description, size, max_price}` extracted in step 2.
- `search_results` — the list from `search_listings`.
- `adjustments` — list of filters relaxed during retry (stretch).
- `selected_item` — the chosen listing dict; **flows into** `compare_price`, `suggest_outfit`, and `create_fit_card`.
- `price_assessment` — dict from `compare_price` (stretch).
- `outfit_suggestion` — string from `suggest_outfit`; **flows into** `create_fit_card`.
- `fit_card` — string from `create_fit_card`.
- `wardrobe` — the wardrobe dict chosen at the start.
- `error` — set only when the interaction ends early; checked first by the caller.

`selected_item` is the clearest example of state passing: one dict object is found in step 3 and reused by reference in steps 5–7.

---

## Error Handling

| Tool | Failure mode | Agent response |
|------|-------------|----------------|
| search_listings | No results match the query | Return `[]` (no exception). The loop retries with the size filter removed, then the price ceiling removed, recording each relaxation. If still empty, it stops with: *"No listings matched 'X'. I tried dropping your size and price filters too. Right now the catalog is trending toward {tags} — want to try one of those?"* and never calls downstream tools. |
| suggest_outfit | Wardrobe is empty | Detect `wardrobe["items"] == []` and ask the LLM for general styling advice for the item alone, returning a useful non-empty string (never crashes, never empty). LLM/network errors are caught → friendly fallback string. |
| create_fit_card | Outfit input is missing or incomplete | Guard against empty/whitespace `outfit` and return a descriptive error string (e.g. *"Can't write a fit card without an outfit suggestion to base it on."*). LLM/network errors are caught → friendly fallback string. |
| compare_price *(stretch)* | Fewer than 2 comparable listings | Return `verdict="not enough data"` with an explanation instead of computing a misleading median. |
| get_trending_styles *(stretch)* | Size slice has no listings | Fall back to global trending tags and note the fallback in the result. |

---

## Architecture

```
                       ┌──────────────────────────────┐
   User query ───────► │  app.py : handle_query()      │  (Gradio UI; picks wardrobe)
                       └───────────────┬───────────────┘
                                       │ run_agent(query, wardrobe)
                                       ▼
        ┌───────────────────────────────────────────────────────────────┐
        │            agent.py : run_agent()  — PLANNING LOOP              │
        │                                                                 │
        │   1. _new_session()  ─────────────►  ┌───────────────────────┐  │
        │   2. parse(query) ─────────────────► │     session (state)   │  │
        │                                      │  query / parsed       │  │
        │   3. search_listings(desc,size,$) ─► │  search_results       │  │
        │          │                           │  adjustments          │  │
        │   results == [] ?                    │  selected_item        │  │
        │     ├─ YES ─► retry w/o size          │  price_assessment    │  │
        │     │         retry w/o max_price     │  outfit_suggestion   │  │
        │     │         still []? get_trending  │  fit_card            │  │
        │     │           └─►[ERROR] set error, │  error               │  │
        │     │               RETURN early ─────┤                       │  │
        │     │               (no downstream)   └───────────┬───────────┘  │
        │     └─ NO ─► selected_item = results[0] ──────────┘              │
        │   5. compare_price(selected_item)        (reads/writes session)  │
        │   6. suggest_outfit(selected_item, wardrobe)                     │
        │   7. create_fit_card(outfit_suggestion, selected_item)           │
        │   8. update_style_profile()  ──► data/user_profile.json (disk)   │
        │   9. return session                                             │
        └───────────────────────────────────┬─────────────────────────────┘
                                             ▼
                       ┌──────────────────────────────┐
                       │ handle_query maps session →   │
                       │  🛍️ listing  👗 outfit  ✨ card │
                       └──────────────────────────────┘

   Tools live in tools.py:  search_listings · suggest_outfit · create_fit_card
                            · compare_price · get_trending_styles
   LLM tools call Groq llama-3.3-70b-versatile via _get_groq_client().
```

---

## AI Tool Plan

<!-- PRATIK — this section should reflect how *you* actually used AI. Edit the wording to match
     what you did, and keep it honest for grading integrity. Draft below. -->

**AI tool used:** Claude (Claude Code), given this `planning.md` and the ASCII diagram above as the spec.

**Milestone 3 — Individual tool implementations:**
For each tool I give Claude that tool's block from the *Tools* section (signature, parameters, return shape, failure mode) plus the `data_loader` helpers, and ask it to fill the body of the matching stub in `tools.py`. Before trusting any output I verify: (1) the signature matches the stub exactly; (2) it uses `load_listings()` instead of re-reading files; (3) the documented failure mode is actually handled (empty list / empty wardrobe / empty outfit). Then I run `pytest tests/test_tools.py` and a few manual queries.

**Milestone 4 — Planning loop and state management:**
I give Claude the *Planning Loop*, *State Management*, and *Architecture* sections together and ask it to implement `run_agent` and `handle_query`. I verify before running that it (a) branches on the `search_listings` result, (b) writes to the `session` keys listed above, (c) returns early on empty search without calling downstream tools, and (d) doesn't hardcode values between steps. I confirm by printing `session` for both the happy path and the no-results path.

---

## A Complete Interaction (Step by Step)

**Example user query:** "I'm looking for a vintage graphic tee under $30. I mostly wear baggy jeans and chunky sneakers. What's out there and how would I style it?"

**Step 1 — Parse.** The loop extracts `description="vintage graphic tee"`, `size=None`, `max_price=30.0` and stores them in `session["parsed"]`.

**Step 2 — Search.** `search_listings("vintage graphic tee", None, 30.0)` scores listings by keyword overlap and returns matches under $30 (e.g. the *Y2K Baby Tee – Butterfly Print* and *Vintage Band Tee – Faded Grey*), best first. The list is non-empty, so the loop sets `session["selected_item"] = results[0]`.

**Step 3 — Price check.** `compare_price(selected_item)` compares the tee's price to the median of all `tops` and returns e.g. `{"verdict": "fair", "comparable_median": 24.0, ...}`, stored in `session["price_assessment"]`.

**Step 4 — Suggest outfit.** `suggest_outfit(selected_item, wardrobe)` is called with the user's example wardrobe (which includes baggy jeans and chunky sneakers) and returns something like: *"Pair this with your baggy dark-wash jeans and chunky sneakers, half-tuck the front, and layer an open flannel for a 90s-grunge fit."* Stored in `session["outfit_suggestion"]`.

**Step 5 — Fit card.** `create_fit_card(outfit_suggestion, selected_item)` returns a caption like: *"found this faded band tee on depop for $22 and it's already my whole personality 🖤 baggy jeans + chunky sneakers, flannel optional. ootd loading…"* Stored in `session["fit_card"]`.

**Final output to user:** the three Gradio panels populate — **🛍️ Top listing** (title, $price, platform, condition, size + the "fair price" verdict), **👗 Outfit idea** (the styling suggestion), and **✨ Your fit card** (the caption).

**Error path:** for *"designer ballgown size XXS under $5"* (nothing under $5 exists — the cheapest listing is $12), `search_listings` returns `[]`. The loop retries without size, then without price, both still empty, calls `get_trending_styles`, sets `session["error"]` to a message naming what it tried plus trending tags, and returns early — the outfit and fit-card panels stay empty.
