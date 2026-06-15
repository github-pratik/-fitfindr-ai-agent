"""
app.py

Gradio interface for FitFindr. handle_query() calls run_agent() and maps the
session results to the three output panels; a small profile panel + save button
expose the cross-session style-memory stretch feature.

Run with:
    python app.py

Then open the localhost URL shown in your terminal (usually http://localhost:7860,
but check your terminal — the port may differ).
"""

import gradio as gr

import profile_store
from agent import run_agent
from utils.data_loader import get_example_wardrobe, get_empty_wardrobe

WARDROBE_OPTIONS = ["Example wardrobe", "Empty wardrobe (new user)", "My saved profile"]


# ── helpers ───────────────────────────────────────────────────────────────────

def _select_wardrobe(choice: str) -> dict:
    if choice == "Empty wardrobe (new user)":
        return get_empty_wardrobe()
    if choice == "My saved profile":
        return profile_store.get_saved_wardrobe()
    return get_example_wardrobe()


def _format_listing(item: dict, price_assessment: dict | None, adjustments: list) -> str:
    lines = [
        item["title"],
        f"${item['price']:.0f} · {item['platform']} · {item['condition']} condition · size {item['size']}",
    ]
    if item.get("brand"):
        lines.append(f"Brand: {item['brand']}")
    lines += ["", item.get("description", "")]
    if price_assessment:
        lines += ["", f"💰 Price check: {price_assessment['explanation']}"]
    if adjustments:
        lines += ["", "🔁 Note: I relaxed " + " and ".join(adjustments) + " to find this."]
    return "\n".join(lines)


# ── query handler ─────────────────────────────────────────────────────────────

def handle_query(user_query: str, wardrobe_choice: str):
    """Run the agent for one query and map the session to the UI panels.

    Returns: (listing_text, outfit_suggestion, fit_card, profile_summary)
    """
    if not user_query or not user_query.strip():
        return "Type what you're looking for first 🙂", "", "", profile_store.profile_summary()

    wardrobe = _select_wardrobe(wardrobe_choice)
    session = run_agent(user_query, wardrobe)
    summary = profile_store.profile_summary()

    # Error branch: show the message, leave outfit + fit card empty.
    if session["error"]:
        return f"🛍️ {session['error']}", "", "", summary

    listing = _format_listing(
        session["selected_item"], session["price_assessment"], session["adjustments"]
    )
    return listing, session["outfit_suggestion"], session["fit_card"], summary


def save_my_wardrobe(wardrobe_choice: str):
    """Persist the selected wardrobe so 'My saved profile' reuses it next session."""
    wardrobe = _select_wardrobe(wardrobe_choice)
    profile_store.save_wardrobe(wardrobe)
    n = len(wardrobe.get("items", []))
    status = (f"✅ Saved “{wardrobe_choice}” ({n} item(s)) to your profile — "
              "pick “My saved profile” next time to reuse it.")
    return status, profile_store.profile_summary()


# ── interface ─────────────────────────────────────────────────────────────────

EXAMPLE_QUERIES = [
    "vintage graphic tee under $30",
    "90s track jacket in size M",
    "flowy midi skirt under $40",
    "black combat boots size 8",
    "designer ballgown size XXS under $5",   # deliberate no-results test
]


def build_interface():
    with gr.Blocks(title="FitFindr") as demo:
        gr.Markdown("""
# FitFindr 🛍️
Find secondhand pieces and get outfit ideas based on your wardrobe.
Describe what you're looking for — include size and price if you want to filter.
FitFindr searches the catalog, checks the price, styles it against your wardrobe, and writes a shareable fit card.
        """)

        with gr.Row():
            query_input = gr.Textbox(
                label="What are you looking for?",
                placeholder="e.g. vintage graphic tee under $30, size M",
                lines=2,
                scale=3,
            )
            wardrobe_choice = gr.Radio(
                choices=WARDROBE_OPTIONS,
                value="Example wardrobe",
                label="Wardrobe",
                scale=1,
            )

        with gr.Row():
            submit_btn = gr.Button("Find it", variant="primary", scale=3)
            save_btn = gr.Button("💾 Save wardrobe to my profile", scale=1)

        profile_md = gr.Markdown(profile_store.profile_summary())
        save_status = gr.Markdown("")

        with gr.Row():
            listing_output = gr.Textbox(label="🛍️ Top listing found", lines=10, interactive=False)
            outfit_output = gr.Textbox(label="👗 Outfit idea", lines=10, interactive=False)
            fitcard_output = gr.Textbox(label="✨ Your fit card", lines=10, interactive=False)

        gr.Examples(
            examples=[[q, "Example wardrobe"] for q in EXAMPLE_QUERIES],
            inputs=[query_input, wardrobe_choice],
            label="Try these queries",
        )

        outputs = [listing_output, outfit_output, fitcard_output, profile_md]
        submit_btn.click(handle_query, [query_input, wardrobe_choice], outputs)
        query_input.submit(handle_query, [query_input, wardrobe_choice], outputs)
        save_btn.click(save_my_wardrobe, [wardrobe_choice], [save_status, profile_md])

    return demo


if __name__ == "__main__":
    demo = build_interface()
    demo.launch()
