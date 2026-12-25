"""PDF word highlighter: processing and Streamlit interface."""

import re
import time
from html import unescape

import pymupdf as fitz
import pandas as pd
import streamlit as st

from pdf_tools.keywords import load_presets

COLOR_PRESETS = {
    "Yellow": "#FFEB3B",
    "Green": "#8BC34A",
    "Pink": "#FF80AB",
    "Orange": "#FFB74D",
    "Blue": "#64B5F6",
    "Custom": None,
}
TICK_COLOR = (1.0, 0.0, 0.0)  # red


# ----------------------------------------------------------------- helpers
def hex_to_rgb(hex_color: str):
    h = hex_color.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))


def parse_words(text: str):
    """Split on new lines / commas / semicolons, trim, remove duplicates (keep order)."""
    parts = re.split(r"[\n,;]+", unescape(text))
    seen, words = set(), []
    for p in parts:
        w = " ".join(p.split())
        if w and w.lower() not in seen:
            seen.add(w.lower())
            words.append(w)
    return words


def normalize(s: str) -> str:
    return " ".join(s.lower().split())


def find_hits(page, word, textpage):
    """Return quads for every occurrence of `word` on the page."""
    try:
        return page.search_for(word, quads=True, textpage=textpage, hit_max=5000)
    except TypeError:  # newer PyMuPDF versions have no hit_max (unlimited)
        return page.search_for(word, quads=True, textpage=textpage)


def highlight_pdf(pdf_bytes, words, rgb, add_ticks, progress_cb):
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    if doc.needs_pass:
        raise ValueError("This PDF is password protected.")

    counts = {w: 0 for w in words}
    pages_found = {w: [] for w in words}
    lowered = [(w, normalize(w)) for w in words]
    total = doc.page_count

    for pno in range(total):
        page = doc[pno]
        tp = page.get_textpage()
        page_text = normalize(tp.extractText())

        if page_text:
            shape = page.new_shape() if add_ticks else None
            drew_tick = False

            for word, low in lowered:
                # quick pre-check: skip the (slower) geometric search if word isn't on the page
                if low not in page_text:
                    continue
                quads = find_hits(page, word, tp)
                if not quads:
                    continue

                counts[word] += len(quads)
                pages_found[word].append(pno + 1)

                annot = page.add_highlight_annot(quads=quads)
                annot.set_colors(stroke=rgb)
                annot.update()

                if add_ticks:
                    for q in quads:
                        # Draw an upright tick in displayed coordinates, then
                        # map it back to the PDF's unrotated drawing space.
                        r = q.rect * page.rotation_matrix
                        s = min(r.height * 0.9, r.width * 0.9)
                        x0 = (r.x0 + r.x1 - s) / 2
                        ym = r.y0 + r.height / 2
                        pts = [
                            fitz.Point(x0, ym),
                            fitz.Point(x0 + s * 0.35, ym + s * 0.35),
                            fitz.Point(x0 + s, ym - s * 0.45),
                        ]
                        shape.draw_polyline([point * page.derotation_matrix for point in pts])
                        shape.finish(color=TICK_COLOR, fill=None,
                                     width=max(1.0, s * 0.14), closePath=False)
                        drew_tick = True

            if add_ticks and drew_tick:
                shape.commit()

        if pno % 5 == 0 or pno == total - 1:
            progress_cb((pno + 1) / total, pno + 1, total)

    out = doc.tobytes(garbage=2, deflate=True)
    doc.close()
    return out, counts, pages_found


def render():
    st.title("🖍️ PDF Highlighter")
    st.caption("Upload a PDF, give it words, and download it with every occurrence highlighted.")

    pdf_file = st.file_uploader("1. Upload PDF", type=["pdf"])

    st.subheader("2. Words to highlight")
    st.button('Load preset keywords', on_click=load_presets, args=('highlighter_words',))
    col_a, col_b = st.columns(2)
    with col_a:
        word_file = st.file_uploader("Upload a word list (.txt / .csv)", type=["txt", "csv"])
    with col_b:
        manual = st.text_area(
            "…or type them here",
            placeholder="One per line, or separated by commas.\nPhrases work too.",
            height=125,
            key='highlighter_words',
        )

    words = []
    if word_file is not None:
        words += parse_words(word_file.getvalue().decode("utf-8", errors="replace"))
    if manual.strip():
        words += parse_words(manual)
    # de-duplicate across both sources
    _seen, _uniq = set(), []
    for w in words:
        if w.lower() not in _seen:
            _seen.add(w.lower())
            _uniq.append(w)
    words = _uniq

    if words:
        st.caption(f"{len(words)} word(s) ready.")

    st.subheader("3. Options")
    choice = st.radio("Highlight colour", list(COLOR_PRESETS), horizontal=True)
    if choice == "Custom":
        color_hex = st.color_picker("Pick a colour", "#FFEB3B")
    else:
        color_hex = COLOR_PRESETS[choice]
        st.markdown(
            f"<div style='width:120px;height:14px;border-radius:7px;background:{color_hex}'></div>",
            unsafe_allow_html=True,
        )

    add_ticks = st.checkbox("✓ Add a tick mark on every occurrence of each word found", value=False)
    st.caption("Matching is case-insensitive.")

    go = st.button("Highlight", type="primary", disabled=not (pdf_file and words))

    if go:
        st.session_state.pop("highlighter_result", None)
        bar = st.progress(0.0, text="Starting…")
        start = time.time()

        def on_progress(frac, done, total):
            bar.progress(frac, text=f"Scanning page {done} of {total}…")

        try:
            out, counts, pages_found = highlight_pdf(
                pdf_file.getvalue(), words, hex_to_rgb(color_hex), add_ticks, on_progress
            )
            bar.progress(1.0, text="Done")
            df = pd.DataFrame(
                {
                    "Word": words,
                    "Found": ["✓" if counts[w] else "✗" for w in words],
                    "Occurrences": [counts[w] for w in words],
                    "Pages": [
                        ", ".join(map(str, pages_found[w][:25]))
                        + (" …" if len(pages_found[w]) > 25 else "")
                        for w in words
                    ],
                }
            )
            st.session_state["highlighter_result"] = {
                "pdf": out,
                "df": df,
                "name": pdf_file.name.rsplit(".", 1)[0] + "_highlighted.pdf",
                "secs": time.time() - start,
            }
        except Exception as e:  # noqa: BLE001
            bar.empty()
            st.error(f"Could not process the PDF: {e}")

    res = st.session_state.get("highlighter_result")
    if res:
        df = res["df"]
        found = int((df["Found"] == "✓").sum())
        st.success(
            f"Done in {res['secs']:.1f}s — {found} of {len(df)} words found, "
            f"{int(df['Occurrences'].sum())} occurrences highlighted."
        )
        st.download_button(
            "⬇️ Download highlighted PDF",
            data=res["pdf"],
            file_name=res["name"],
            mime="application/pdf",
            type="primary",
            on_click='ignore',
        )
        st.dataframe(df, use_container_width=True, hide_index=True)
