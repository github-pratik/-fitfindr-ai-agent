# FitFindr 🛍️

A multi-tool AI agent for secondhand fashion. Give it one natural-language
request — *"vintage graphic tee under $30, size M"* — and it searches a catalog
of secondhand listings, checks whether the price is fair, styles the find against
your wardrobe, and writes a shareable "fit card" caption. A planning loop decides
the order of operations and reacts when a tool comes back empty.

> CodePath AI201 · Project 2. Built on the same free Groq LLM as Project 1.

---

## Quickstart

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
echo "GROQ_API_KEY=your_key_here" > .env      # free key at https://console.groq.com
```

```bash
python utils/data_loader.py     # sanity check: 40 listings, 10 wardrobe items
pytest tests/ -v                # 21 tests (LLM tests skip without a key)
python agent.py                 # CLI: happy path + no-results path
python app.py                   # Gradio UI at http://localhost:7860
```

---

## Tool inventory

All five tools live in `tools.py`. The two LLM tools call Groq
`llama-3.3-70b-versatile`; the other three are pure Python (deterministic, no API).

| Tool | Inputs | Output | Purpose |
|------|--------|--------|---------|
| **search_listings** | `description (str)`, `size (str\|None)`, `max_price (float\|None)` | `list[dict]` — matching listings, best match first (`[]` if none) | Keyword-search the catalog with optional size/price filters. Entry point of every run. |
| **suggest_outfit** | `new_item (dict)`, `wardrobe (dict)` | `str` — 1–2 outfit ideas | Style the find against the user's wardrobe (or give general advice if the wardrobe is empty). |
| **create_fit_card** | `outfit (str)`, `new_item (dict)` | `str` — a 2–4 sentence caption | Turn the outfit into a casual, shareable OOTD caption (high temperature → varies each time). |
| **compare_price** *(stretch)* | `item (dict)`, `listings (list[dict]\|None)` | `dict` — `{verdict, item_price, comparable_median, n_comparables, explanation}` | Judge whether the price is fair vs. same-category listings. |
| **get_trending_styles** *(stretch)* | `size (str\|None)`, `top_n (int)` | `dict` — `{trending: [(tag, count)…], size, note}` | Surface the most common style tags (optionally for a size) as a "what's trending" signal. |

A listing dict has: `id, title, description, category, style_tags (list), size, condition, price (float), colors (list), brand, platform`.

---

## How the planning loop works

`agent.py:run_agent()` is a **conditional** loop — it branches on what each tool
returns and only calls the downstream tools when there's a real item to work with.

1. **Parse** the query into `description`, `size`, `max_price` with rules (regex for
   price, a size vocabulary for size, the rest as description). Wardrobe-context
   clauses like *"I mostly wear baggy jeans"* are stripped so they don't pollute the
   item search. *(Rule-based parsing was chosen over an LLM call because it's
   deterministic and testable.)*
2. **Search.** Call `search_listings`. **The decisive branch is whether the result is empty:**
   - empty → **retry** without the size filter;
   - still empty → **retry** without the price cap (recording what was relaxed);
   - still empty → call `get_trending_styles`, set `session["error"]` with trending
     suggestions, and **return early** — `suggest_outfit`/`create_fit_card` are never
     called on empty input.
3. **Select** the top match → `session["selected_item"]`.
4. **Price check** with `compare_price`.
5. **Suggest outfit** against the wardrobe.
6. **Fit card** from the outfit + item.
7. **Remember** the user's size/style preferences to disk (stretch).

Because behavior changes with the search result (early-exit vs. full pipeline, and
which filters get relaxed), the agent responds to context rather than running a
fixed script.

---

## State management

A single `session` dict (`agent.py:_new_session`) is the source of truth for one
interaction. Each tool writes its result to a named key, and the next step reads
it — the user never re-enters anything and nothing is hardcoded between steps.

`query → parsed → search_results → selected_item → price_assessment →
outfit_suggestion → fit_card`, plus `adjustments` (relaxed filters), `trending`
(fallback), and `error` (set only on early exit). `selected_item` is the clearest
example: one dict found in step 2 is reused by reference in `compare_price`,
`suggest_outfit`, and `create_fit_card`.

---

## Error handling (one owned failure mode per tool)

| Tool | Failure mode | Response |
|------|--------------|----------|
| search_listings | no match | returns `[]`; the loop retries with relaxed filters, then surfaces trending styles and stops |
| suggest_outfit | empty wardrobe | returns general styling advice (never empty); LLM errors caught → friendly fallback string |
| create_fit_card | empty/whitespace outfit | returns a descriptive error string (no exception); LLM errors caught → fallback |
| compare_price | < 2 comparables | returns `verdict="not enough data"` with an explanation |
| get_trending_styles | size has no listings | falls back to catalog-wide trends and says so |

**Concrete example from testing** (full drills in [`docs/failure_modes.md`](docs/failure_modes.md)):

```bash
$ python -c "from tools import create_fit_card, search_listings; \
  print(create_fit_card('', search_listings('graphic tee', None, 50)[0]))"
⚠️ Can't write a fit card without an outfit suggestion to base it on. Run suggest_outfit first.
```

And the full agent on an impossible query (`designer ballgown size XXS under $5`)
returns a helpful message naming what it tried plus trending alternatives, with
`fit_card` left as `None`.

---

## Stretch features (all four)

- **Retry + fallback** — the loop loosens the size then price filters before giving up.
- **Price comparison** — `compare_price` (4th tool) judges the price vs. category median.
- **Style-profile memory** — `profile_store.py` persists preferred sizes, favorite
  styles, and a saved wardrobe to `data/user_profile.json` (git-ignored). The UI has a
  "My saved profile" wardrobe option and a Save button, and shows what FitFindr
  remembers across sessions.
- **Trend awareness** — `get_trending_styles` (5th tool). *Honest note:* real
  fashion-platform APIs block automated access (Project 1 hit repeated HTTP 403s), so
  "trending" here is derived from the FitFindr catalog as a stand-in for a live feed.

---

## Project structure

```
tools.py            # 5 tools
agent.py            # query parsing + planning loop + session state
app.py              # Gradio UI (handle_query, save-profile, 3 output panels)
profile_store.py    # cross-session style memory (stretch)
utils/data_loader.py# provided data helpers
data/               # listings.json (40), wardrobe_schema.json
tests/              # test_tools.py, test_agent.py  (21 tests)
docs/failure_modes.md
planning.md         # the spec, written before the code
```

---

## Spec reflection

<!-- PRATIK — rewrite this in your own words (required: one way the spec helped,
     one way the implementation diverged and why). Draft to react to: -->
- **One way the spec helped:** writing the tool signatures and failure modes in
  `planning.md` first meant each tool had an exact contract before any code — the
  empty-list / empty-wardrobe / empty-outfit cases were designed, not patched in later.
- **One way the implementation diverged:** the plan called the memory module
  `profile.py`, but `profile` is a Python standard-library module, so it was renamed
  `profile_store.py` to avoid the import clash. The query parser also gained a step
  that wasn't in the original spec — stripping wardrobe-context clauses ("I mostly
  wear…") so they don't skew the item search.

## AI usage

<!-- PRATIK — rewrite in your own words. Requirement: ≥2 specific instances of what
     you directed the AI to do and what you changed/overrode. Honest draft: -->
1. **Tool implementations.** I gave Claude each tool's block from `planning.md`
   (signature, return shape, failure mode) and asked it to fill the matching stub in
   `tools.py`. I reviewed each against the spec before running it and kept the
   token-aware size matcher after spotting that a naive substring check makes size
   `"S"` wrongly match `"US 7"`.
2. **Planning loop + UI.** I gave Claude the *Planning Loop*, *State Management*, and
   *Architecture* sections plus the diagram and asked for `run_agent` and
   `handle_query`. I verified it branches on the search result and never calls the
   LLM tools on an empty search, and confirmed both paths by printing the session.
