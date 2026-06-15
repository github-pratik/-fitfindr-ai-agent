# Demo video script (3–5 min)

Covers everything the rubric asks for: a full multi-step interaction through all 3
required tools, narration of which tool runs and why, visible state passing, and a
triggered failure with a graceful response.

## Setup (before recording)
```bash
source .venv/bin/activate
python app.py        # leave running at http://localhost:7860
```
Have a second terminal ready for the CLI/failure parts.

## 1. Intro (~20s)
"This is FitFindr — a multi-tool agent for thrifting. One natural-language request
goes in; it searches listings, checks the price, styles the find against my
wardrobe, and writes a shareable caption. The agent decides the order and reacts
when a tool comes back empty."

## 2. Happy path in the UI (~90s) — all 3 required tools + state
- Wardrobe = **Example wardrobe**. Query: `vintage graphic tee under $30`. Hit **Find it**.
- Narrate as the panels fill:
  - 🛍️ **Top listing** — "The agent **parsed** '$30' as a price cap, called
    **search_listings**, ranked the matches, and picked the top one. The 💰 price
    line is the **compare_price** tool judging it against other tops."
  - 👗 **Outfit idea** — "**suggest_outfit** took *that exact listing* plus my
    wardrobe and named real pieces I own — baggy jeans, the denim jacket. That's
    **state passing**: the item found in step one flowed straight in, I never
    re-typed it."
  - ✨ **Fit card** — "**create_fit_card** turned the outfit into a caption — and it
    names the same item, price, and platform."

## 3. State passing, shown explicitly (~45s) — CLI
Second terminal:
```bash
python agent.py
```
"The CLI prints the session. Notice `selected_item` is the same object that feeds
the outfit and the fit card — one dict, reused by reference across three tools."

## 4. Triggered failure + graceful recovery (~60s)
- In the UI, run the example query `designer ballgown size XXS under $5`.
- Narrate: "Nothing under $5 exists. **search_listings returns an empty list** — so
  the planning loop retries without the size filter, then without the price cap,
  still finds nothing, and **falls back to trending styles** instead of crashing.
  The outfit and fit-card panels stay empty — `suggest_outfit` is never called on
  empty input. That's the agent reacting to context."
- (Optional) show `docs/failure_modes.md` or run Drill 3:
  ```bash
  python -c "from tools import create_fit_card, search_listings; print(create_fit_card('', search_listings('tee', None, 50)[0]))"
  ```

## 5. Stretch: memory (~30s, optional)
- Pick **Example wardrobe** → click **💾 Save wardrobe to my profile**.
- Switch to **My saved profile**, run another query. "It remembered my wardrobe —
  no re-describing. The profile line shows the sizes and styles it's learned across
  sessions."

## 6. Wrap (~15s)
"Five tools, a conditional planning loop, state in one session object, and a
graceful failure path — all on the free Groq tier."
