"""Standalone Streamlit interface for the supersede workflow."""

import base64
import hashlib
from pathlib import Path

import streamlit as st
import streamlit.components.v1 as components

from slip_sheet import (
    build_pdf, drawing_counts, extract_pages, key, match_sheets, open_pdf, preview,
    read_sheets, tesseract_path,
)

region_picker = components.declare_component(
    "sheet_regions", path=str(Path(__file__).parent / "component")
)


def upload_id(upload):
    return hashlib.sha256(upload.getbuffer()).hexdigest()


@st.cache_data(max_entries=8, show_spinner=False)
def cached_preview(source_id, index, _data):
    return preview(_data, index)


def show_region_picker(data, source_id, page_count):
    index = st.selectbox("Current PDF preview page", range(page_count),
                         format_func=lambda i: f"Page {i + 1}")
    encoded = base64.b64encode(cached_preview(source_id, index, data)).decode("ascii")
    widget_key = f"drawing-region-{source_id}"
    return region_picker(image=encoded, saved=st.session_state.get(widget_key),
                         key=widget_key, default=[])


def sheet_label(sheet):
    return f"Page {sheet.index + 1} · {sheet.number or '?'}"


def issues(sheets):
    counts = drawing_counts(sheets)
    return {s.index: ", ".join(reason for condition, reason in (
        (not s.number, "Drawing number unreadable"),
        (counts[key(s.number)] > 1, "Duplicate number"),
    ) if condition) for s in sheets}


def unmatched_rows(sheets, other, assigned, side):
    problems = issues(sheets)
    other_problems = issues(other)
    by_number = {}
    for sheet in other:
        by_number.setdefault(key(sheet.number), []).append(sheet)
    rows = []
    for sheet in sheets:
        if sheet.index in assigned:
            continue
        same_number = by_number.get(key(sheet.number), []) if sheet.number else []
        if problems[sheet.index]:
            reason = problems[sheet.index]
        elif len(same_number) > 1:
            reason = f"Duplicate number in {side} PDF"
        elif not same_number:
            reason = f"No matching number in {side} PDF"
        elif other_problems[same_number[0].index]:
            reason = f"{side.capitalize()} PDF: {other_problems[same_number[0].index]}"
        else:
            reason = "Pair requires manual review"
        rows.append({"Page": sheet.index + 1, "Drawing": sheet.number, "Review": reason})
    return rows


def review_pairs(current, revised, pairs, batch_key):
    st.subheader("Review sheet pairs")
    if pairs:
        st.dataframe([
            {"Current page": old + 1, "Current drawing": current[old].number,
             "Revised page": new + 1, "Revised drawing": revised[new].number}
            for old, new in sorted(pairs.items())
        ], hide_index=True, width="stretch")
    else:
        st.warning("No drawing pairs are selected. Check the drawing numbers read below, "
                   "adjust the rectangle and match again, or pair the pages manually.")

    columns = st.columns(2)
    for column, label, rows in zip(columns, ("Unpaired current sheets", "Unpaired revised sheets"), (
        unmatched_rows(current, revised, pairs, "revised"),
        unmatched_rows(revised, current, set(pairs.values()), "current"),
    )):
        with column:
            st.markdown(f"**{label} ({len(rows)})**")
            if rows:
                st.dataframe(rows, hide_index=True, width="stretch")

    with st.expander("Pair or remove sheets manually"):
        old = st.selectbox("Current sheet", range(len(current)),
                           format_func=lambda i: sheet_label(current[i]), key=f"old-{batch_key}")
        new = st.selectbox("Revised sheet", range(len(revised)),
                           format_func=lambda i: sheet_label(revised[i]), key=f"new-{batch_key}")
        remove, apply = st.columns(2)
        if apply.button("Save pair", key=f"pair-{batch_key}"):
            if new in pairs.values() and pairs.get(old) != new:
                st.error("That revised sheet is already paired. Remove its existing pair first.")
            else:
                pairs[old] = new
                st.rerun()
        if remove.button("Remove current pair", disabled=old not in pairs, key=f"remove-{batch_key}"):
            pairs.pop(old)
            st.rerun()


def main():
    st.set_page_config(page_title="Supersede Drawings", layout="wide")
    st.title("Supersede Drawings")
    columns = st.columns(2)
    old_upload = columns[0].file_uploader("Current drawing set", type="pdf", key="current")
    new_upload = columns[1].file_uploader("Revised drawing set", type="pdf", key="revised")
    if old_upload is None or new_upload is None:
        st.session_state.pop("batch", None)
        return

    old_id, new_id = upload_id(old_upload), upload_id(new_upload)
    old_data, new_data = old_upload.getvalue(), new_upload.getvalue()
    try:
        with open_pdf(old_data) as old_doc, open_pdf(new_data) as new_doc:
            page_count = len(old_doc)
    except (ValueError, RuntimeError) as exc:
        st.error(f"Could not open drawing sets. {exc}")
        return

    st.subheader("Select the drawing number")
    st.caption("Draw a tight rectangle around the drawing number. The same area is used on every sheet in both PDFs.")
    if not tesseract_path():
        st.caption("Install Tesseract with English data to read drawing numbers from scanned sheets.")
    selected = tuple(show_region_picker(old_data, old_id, page_count))
    signature = (old_id, new_id, selected)
    if st.session_state.get("batch", {}).get("signature") != signature:
        st.session_state.pop("batch", None)

    if st.button("Match sheets", type="primary", disabled=len(selected) != 4):
        progress = st.progress(0, text="Reading current drawing set")
        ocr_warnings = []
        try:
            current = read_sheets(old_data, selected, lambda n, total: progress.progress(
                .5 * n / total, text=f"Reading current page {n} of {total}"),
                warn=lambda message: ocr_warnings.append(f"Current PDF · {message}"))
            revised = read_sheets(new_data, selected, lambda n, total: progress.progress(
                .5 + .5 * n / total, text=f"Reading revised page {n} of {total}"),
                warn=lambda message: ocr_warnings.append(f"Revised PDF · {message}"))
            st.session_state.batch = {
                "signature": signature, "current": current, "revised": revised,
                "pairs": match_sheets(current, revised), "ocr_warnings": ocr_warnings,
            }
        except (ValueError, RuntimeError) as exc:
            st.error(str(exc))
        finally:
            progress.empty()

    batch = st.session_state.get("batch")
    if batch is None:
        return
    current, revised, pairs = batch["current"], batch["revised"], batch["pairs"]
    if batch["ocr_warnings"]:
        with st.expander("OCR issues"):
            st.write("\n\n".join(batch["ocr_warnings"]))
    batch_key = hashlib.sha256(repr(signature).encode()).hexdigest()[:16]
    review_pairs(current, revised, pairs, batch_key)

    st.subheader("Export drawings")
    copy_markups = st.checkbox("Copy editable markups to revised sheets")
    st.caption("Each revised sheet goes directly before its old sheet. The old sheet receives a "
               "diagonal red SUPERSEDE stamp.")
    version = (tuple(sorted(pairs.items())), copy_markups)
    if batch.get("export_version") != version:
        batch.pop("export", None)
    if st.button("Confirm pairs and generate PDF", type="primary", disabled=not pairs):
        try:
            batch["export"] = build_pdf(old_data, new_data, pairs, copy_markups)
            batch["export_version"] = version
        except (ValueError, RuntimeError) as exc:
            st.error(f"Could not generate the updated drawing set. {exc}")

    if "export" in batch:
        pdf, warnings = batch["export"]
        st.success(f"Inserted {len(pairs)} revised sheet(s) and stamped their previous versions.")
        if warnings:
            st.warning("Markup transfer report\n\n" + "\n\n".join(warnings))
        st.download_button("Download updated drawing set", pdf,
                           f"{Path(old_upload.name).stem}_superseded.pdf",
                           "application/pdf", on_click="ignore")

    unused = sorted(set(range(len(revised))) - set(pairs.values()))
    if unused:
        if st.button("Prepare unpaired revised sheets"):
            try:
                batch["unpaired"] = (unused, extract_pages(new_data, unused))
            except (ValueError, RuntimeError) as exc:
                st.error(f"Could not extract the unpaired sheets. {exc}")
        unpaired = batch.get("unpaired")
        if unpaired and unpaired[0] == unused:
            st.download_button("Download unpaired revised sheets", unpaired[1],
                               f"{Path(new_upload.name).stem}_unpaired.pdf",
                               "application/pdf", on_click="ignore")


if __name__ == "__main__":
    main()
