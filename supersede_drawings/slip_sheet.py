"""PDF region extraction, matching, and slip-sheet export."""

from collections import Counter
from dataclasses import dataclass
import math
import os
from pathlib import Path
import shutil
import subprocess

import pymupdf as fitz


@dataclass(frozen=True)
class Sheet:
    index: int
    number: str


def open_pdf(data):
    doc = fitz.open(stream=data, filetype="pdf")
    if doc.needs_pass or not len(doc):
        doc.close()
        raise ValueError("Use a PDF with at least one page and no password.")
    return doc


def preview(data, index):
    with open_pdf(data) as doc:
        page = doc[index]
        zoom = min(2400 / max(page.rect.width, page.rect.height), 3)
        return doc[index].get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False).tobytes("png")


def region_rect(page, region):
    x0, y0, x1, y1 = region
    if not (0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1):
        raise ValueError("Draw each rectangle inside the preview.")
    return fitz.Rect(x0 * page.rect.width, y0 * page.rect.height,
                     x1 * page.rect.width, y1 * page.rect.height)


def tesseract_path():
    configured = os.environ.get("TESSERACT_CMD")
    standard = Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Tesseract-OCR" / "tesseract.exe"
    return configured or shutil.which("tesseract") or (str(standard) if standard.is_file() else None)


def read_region(page, region, executable, warn):
    clip = region_rect(page, region)
    native_clip = clip * page.derotation_matrix
    words = page.get_text("words", sort=True)
    text = " ".join(word[4] for word in words if native_clip.contains(
        fitz.Point((word[0] + word[2]) / 2, (word[1] + word[3]) / 2)))
    if not text.strip() and executable:
        zoom = min(300 / 72, 3000 / max(clip.width, clip.height))
        pixmap = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), clip=clip,
                                 colorspace=fitz.csGRAY, alpha=False, annots=False)
        if pixmap.width and pixmap.height:
            try:
                result = subprocess.run(
                    [executable, "stdin", "stdout", "-l", "eng", "--psm", "7"],
                    input=pixmap.tobytes("png"), capture_output=True, timeout=30, check=True,
                )
            except (OSError, subprocess.SubprocessError):
                if warn:
                    warn(f"Page {page.number + 1}: OCR could not read the drawing number.")
                return ""
            text = result.stdout.decode("utf-8", errors="replace")
    return " ".join(text.split())


def read_sheets(data, region, progress=None, warn=None):
    executable = tesseract_path()
    with open_pdf(data) as doc:
        sheets = []
        for page in doc:
            number = read_region(page, region, executable, warn)
            sheets.append(Sheet(page.number, number))
            if progress:
                progress(len(sheets), len(doc))
        return sheets


def key(value):
    return value.strip().casefold()


def drawing_counts(sheets):
    return Counter(key(sheet.number) for sheet in sheets if sheet.number)


def match_sheets(current, revised):
    current_counts = drawing_counts(current)
    revised_counts = drawing_counts(revised)
    unique_revised = {key(sheet.number): sheet for sheet in revised
                      if revised_counts[key(sheet.number)] == 1}
    pairs = {}
    for sheet in current:
        number = key(sheet.number)
        candidate = unique_revised.get(number)
        if current_counts[number] == 1 and candidate is not None:
            pairs[sheet.index] = candidate.index
    return pairs


def stamp_page(page):
    text = "SUPERSEDE"
    bounds = page.rect
    diagonal = math.hypot(bounds.width, bounds.height)
    direction = fitz.Point(bounds.width / diagonal, -bounds.height / diagonal)
    normal = fitz.Point(-direction.y, direction.x)
    font = fitz.Font("hebo")
    unit_width = font.text_length(text, fontsize=1)
    unit_height = font.ascender - font.descender
    size = .96 * min(
        bounds.width / (unit_width * direction.x + unit_height * normal.x),
        bounds.height / (-unit_width * direction.y + unit_height * normal.y),
    )
    center = (bounds.tl + bounds.br) * .5
    start = center - direction * (unit_width * size / 2)
    start += normal * ((font.ascender + font.descender) * size / 2)
    derotate = page.derotation_matrix
    origin = start * derotate
    axis = (start + direction) * derotate - origin
    angle = -math.degrees(math.atan2(axis.y, axis.x))
    page.insert_text(origin, text, fontname="hebo", fontsize=size,
                     color=(1, 0, 0), fill_opacity=.72,
                     morph=(origin, fitz.Matrix(angle)), overlay=True)


def copy_annotations(source, target):
    """Copy editable markup types with geometry supported by PyMuPDF."""
    if not (source.rect == target.rect and source.rotation == target.rotation):
        if any(source.annots()):
            return ["Markup transfer requires matching displayed page size and rotation."]
        return []

    creators = {
        "Text": lambda a: target.add_text_annot(a.rect.tl, a.info["content"]),
        "FreeText": lambda a: target.add_freetext_annot(
            a.rect, a.info["content"], rotate=a.rotation % 360 if a.rotation >= 0 else 0),
        "Square": lambda a: target.add_rect_annot(a.rect),
        "Circle": lambda a: target.add_circle_annot(a.rect),
        "Line": lambda a: target.add_line_annot(*a.vertices),
        "PolyLine": lambda a: target.add_polyline_annot(a.vertices),
        "Polygon": lambda a: target.add_polygon_annot(a.vertices),
        "Ink": lambda a: target.add_ink_annot(a.vertices),
    }
    for name, add in (("Highlight", target.add_highlight_annot),
                      ("Underline", target.add_underline_annot),
                      ("StrikeOut", target.add_strikeout_annot),
                      ("Squiggly", target.add_squiggly_annot)):
        creators[name] = lambda a, add=add: add(
            [fitz.Quad(a.vertices[i:i + 4]) for i in range(0, len(a.vertices), 4)])

    warnings = []
    for annotation in source.annots():
        name = annotation.type[1]
        create = creators.get(name)
        if create is None:
            warnings.append(f"Skipped unsupported {name} markup.")
            continue
        copied = None
        try:
            copied = create(annotation)
            info = annotation.info
            copied.set_info(**{field: info[field] for field in
                               ("content", "title", "subject", "creationDate", "modDate")})
            if name != "FreeText":
                copied.set_colors(annotation.colors)
            if name in {"Square", "Circle", "Line", "PolyLine", "Polygon", "Ink"}:
                copied.set_border(annotation.border)
            if name in {"Line", "PolyLine", "Polygon"}:
                copied.set_line_ends(*annotation.line_ends)
            if annotation.opacity >= 0:
                copied.set_opacity(annotation.opacity)
            copied.set_flags(annotation.flags)
            copied.update()
        except (ValueError, RuntimeError, TypeError) as exc:
            if copied is not None:
                target.delete_annot(copied)
            warnings.append(f"Could not copy {name} markup: {exc}")
    return warnings


def build_pdf(current_data, revised_data, pairs, copy_markups=False):
    if not pairs or len(set(pairs.values())) != len(pairs):
        raise ValueError("Select at least one pair. Each revised sheet can be used once.")
    warnings = []
    with open_pdf(current_data) as current, open_pdf(revised_data) as revised:
        if any(not (0 <= old < len(current) and 0 <= new < len(revised))
               for old, new in pairs.items()):
            raise ValueError("A matched page is outside the uploaded PDF.")
        for old, new in sorted(pairs.items(), reverse=True):
            stamp_page(current[old])
            current.insert_pdf(revised, from_page=new, to_page=new, start_at=old)
            if copy_markups:
                warnings.extend(f"Current page {old + 1}: {message}"
                                for message in copy_annotations(current[old + 1], current[old]))
        return current.tobytes(garbage=3, deflate=True), warnings


def extract_pages(data, indices):
    with open_pdf(data) as source:
        source.select(list(indices))
        return source.tobytes(garbage=3, deflate=True)
