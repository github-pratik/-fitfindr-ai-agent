# Failure-mode drills (Milestone 5)

Each FitFindr tool owns its failure mode. Below are the exact commands from the
project spec and the actual (graceful) output — no exceptions, no silent crashes.
Captured on the real dataset; use one of these for the demo video.

## Drill 1 — `search_listings` finds nothing → returns `[]`
```bash
python -c "from tools import search_listings; print(search_listings('designer ballgown', size='XXS', max_price=5))"
```
```
[]
```
Nothing under $5 exists (cheapest listing is $12), so the search returns an empty
list rather than raising. The planning loop then takes over (see Drill 4).

## Drill 2 — `suggest_outfit` with an empty wardrobe → general styling advice
```bash
python -c "
from tools import search_listings, suggest_outfit
from utils.data_loader import get_empty_wardrobe
results = search_listings('vintage graphic tee', size=None, max_price=50)
print(suggest_outfit(results[0], get_empty_wardrobe()))
"
```
Returns a useful, non-empty paragraph of general styling ideas (high-waisted jeans,
denim/flannel layering, footwear options) instead of crashing or returning "".

## Drill 3 — `create_fit_card` with an empty outfit → descriptive error string
```bash
python -c "
from tools import search_listings, create_fit_card
results = search_listings('vintage graphic tee', size=None, max_price=50)
print(repr(create_fit_card('', results[0])))
"
```
```
"⚠️ Can't write a fit card without an outfit suggestion to base it on. Run suggest_outfit first."
```
A descriptive string, returned — not a Python exception.

## Drill 4 — full agent on an impossible query → graceful error, no fit card
```bash
python -c "
from agent import run_agent
from utils.data_loader import get_example_wardrobe
s = run_agent('designer ballgown size XXS under \$5', get_example_wardrobe(), remember=False)
print('ERROR:', s['error'])
print('fit_card is None:', s['fit_card'] is None)
"
```
```
ERROR: No listings matched "designer ballgown" in size XXS under $5. I also tried
loosening your size and price filters with no luck. Right now the catalog is
trending toward: vintage, classic, streetwear — try one of those, a broader
description, or a higher price.
fit_card is None: True
```
The loop retried without size, then without the price cap, fell back to trending
suggestions, and stopped — `suggest_outfit` / `create_fit_card` were never called
on empty input.
