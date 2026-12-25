import subprocess
import unittest
from unittest.mock import patch

import pymupdf as fitz

from slip_sheet import Sheet, match_sheets, read_sheets, build_pdf, stamp_page


def drawing(numbers, revision, markup=False):
    with fitz.open() as doc:
        for number in numbers:
            page = doc.new_page(width=400, height=300)
            page.insert_text((30, 40), number)
            page.insert_text((30, 75), revision)
            if markup:
                page.add_text_annot((100, 100), 'Check this')
                page.add_highlight_annot(page.search_for(number))
        return doc.tobytes()


class SlipSheetTests(unittest.TestCase):
    def test_extract_pair_and_export(self):
        old = drawing(['A101', 'A102'], 'P01', True)
        new = drawing(['A103', 'A101'], 'P02')
        region = (0, 0, .4, .18)
        current = read_sheets(old, region)
        revised = read_sheets(new, region)
        self.assertEqual(current[0], Sheet(0, 'A101'))
        self.assertEqual(match_sheets(current, revised), {0: 1})
        pdf, warnings = build_pdf(old, new, {0: 1}, copy_markups=True)
        self.assertFalse(warnings)
        with fitz.open(stream=pdf) as doc:
            self.assertEqual(len(doc), 3)
            self.assertIn('P02', doc[0].get_text())
            self.assertIn('SUPERSEDE', doc[1].get_text())
            self.assertNotIn('SUPERSEDE', doc[0].get_text())
            self.assertIn('A102', doc[2].get_text())
            self.assertEqual([a.type[1] for a in doc[0].annots()], ['Text', 'Highlight'])
            self.assertEqual(list(doc[0].annots())[0].info['content'], 'Check this')

    def test_only_unique_readable_drawing_numbers_are_paired(self):
        old = [Sheet(0, 'A101'), Sheet(1, 'A102'), Sheet(2, '')]
        new = [Sheet(0, 'a101'), Sheet(1, 'A102'),
               Sheet(2, 'A102'), Sheet(3, 'A103')]
        self.assertEqual(match_sheets(old, new), {0: 0})

    def test_rejects_reusing_a_revised_sheet(self):
        old = drawing(['A101', 'A102'], 'P01')
        new = drawing(['A101'], 'P02')
        with self.assertRaises(ValueError):
            build_pdf(old, new, {0: 0, 1: 0})

    def test_ocr_failure_leaves_the_sheet_available_for_manual_pairing(self):
        region = (0, 0, .4, .18)
        warnings = []
        with patch("slip_sheet.tesseract_path", return_value="tesseract"), patch(
            "slip_sheet.subprocess.run", side_effect=subprocess.TimeoutExpired("tesseract", 30)
        ):
            sheets = read_sheets(drawing(["A101", ""], ""), region, warn=warnings.append)
        self.assertEqual(sheets, [Sheet(0, "A101"), Sheet(1, "")])
        self.assertEqual(len(warnings), 1)


    def test_multiple_revisions_go_before_their_own_old_sheet(self):
        old = drawing(["A101", "A102", "A103"], "P01")
        new = drawing(["A103", "A101"], "P02")
        region = (0, 0, .4, .18)
        pairs = match_sheets(read_sheets(old, region), read_sheets(new, region))
        pdf, _ = build_pdf(old, new, pairs)
        with fitz.open(stream=pdf) as doc:
            self.assertEqual([page.get_text().splitlines() for page in doc], [
                ["A101", "P02"], ["A101", "P01", "SUPERSEDE"], ["A102", "P01"],
                ["A103", "P02"], ["A103", "P01", "SUPERSEDE"],
            ])

    def test_stamp_spans_page_diagonally_in_display_coordinates(self):
        for rotation in (0, 90, 180, 270):
            with self.subTest(rotation=rotation), fitz.open() as doc:
                page = doc.new_page(width=400, height=300)
                page.set_rotation(rotation)
                stamp_page(page)
                blocks = page.get_text("dict")["blocks"]
                line = blocks[0]["lines"][0]
                span = line["spans"][0]
                self.assertEqual(span["text"], "SUPERSEDE")
                self.assertEqual(span["color"], 0xFF0000)
                x, y = line["dir"]
                matrix = page.rotation_matrix
                direction = fitz.Point(x, y) * matrix - fitz.Point(0, 0) * matrix
                self.assertGreater(direction.x, .2)
                self.assertLess(direction.y, -.2)
                bbox = fitz.Rect(span["bbox"]) * matrix
                self.assertGreater(bbox.width, page.rect.width * .78)
                self.assertGreater(bbox.height, page.rect.height * .78)

    def test_tight_selection_reads_full_drawing_number(self):
        data = drawing(["A101"], "P01")
        with fitz.open(stream=data) as doc:
            box = doc[0].search_for("A101")[0]
        region = ((box.x0 + 1) / 400, (box.y0 + 3) / 300,
                  (box.x1 - 1) / 400, (box.y1 - 3) / 300)
        with patch("slip_sheet.tesseract_path", return_value=None):
            self.assertEqual(read_sheets(data, region), [Sheet(0, "A101")])
