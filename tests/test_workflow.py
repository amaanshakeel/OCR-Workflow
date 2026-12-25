"""Regression checks for the OCR -> orientation -> highlighting workflow."""

import unittest
import subprocess
from pathlib import Path
from io import BytesIO
from unittest.mock import patch

import pymupdf as fitz
from streamlit.testing.v1 import AppTest

from pdf_tools.keywords import PRESET_KEYWORDS
from pdf_tools.ocr import ocr_pdf
from pdf_tools.workflow import prepare_pdf, apply_keywords
from pdf_tools.orientation import find_tesseract
from pdf_tools.highlighter import highlight_pdf, parse_words


def sample_pdf(rotation=90):
    with fitz.open() as doc:
        page = doc.new_page()
        page.insert_text((72, 72), 'Ceramic ceramic Tile Waterproofing Concrete CustomWord')
        page.set_rotation(rotation)
        doc.set_metadata({'title': 'Construction sheet'})
        return doc.tobytes()


class WorkflowTests(unittest.TestCase):
    def test_presets_are_clean_and_complete(self):
        self.assertEqual(len(PRESET_KEYWORDS), 29)
        self.assertIn('Acoustic Underlayment', PRESET_KEYWORDS)
        self.assertIn('Porcelain', PRESET_KEYWORDS)
        self.assertIn('Laticrete', PRESET_KEYWORDS)
        self.assertTrue(all(word == word.strip() and '&#' not in word for word in PRESET_KEYWORDS))
        self.assertEqual(parse_words('Porcelain&#x20;\n TILE;tile'), ['Porcelain', 'TILE'])

    def test_ticks_read_upright_after_rotating_baked_in_text(self):
        with fitz.open() as doc:
            page = doc.new_page()
            page.insert_text((300, 450), 'Ceramic Tile Concrete Waterproofing', rotate=90)
            page.set_rotation(90)
            data = doc.tobytes()
        out, _, _ = highlight_pdf(data, ['Ceramic'], (1, 1, 0), True, lambda *args: None)
        with fitz.open(stream=out, filetype='pdf') as doc:
            page = doc[0]
            tick = next(d for d in page.get_drawings() if d['type'] == 's')
            start = tick['items'][0][1] * page.rotation_matrix
            elbow = tick['items'][0][2] * page.rotation_matrix
            end = tick['items'][1][2] * page.rotation_matrix
            self.assertLess(start.x, elbow.x)
            self.assertLess(elbow.x, end.x)
            self.assertLess(end.y, elbow.y)

    def test_digital_pdf_is_preserved_without_ocr_dependency(self):
        with patch('pdf_tools.ocr.find_tesseract', return_value=None):
            out, report = ocr_pdf(sample_pdf())
        with fitz.open(stream=out, filetype='pdf') as doc:
            self.assertEqual(doc[0].rotation, 90)
            self.assertEqual(doc.metadata['title'], 'Construction sheet')
            self.assertEqual(len(doc[0].search_for('Ceramic')), 2)
        self.assertEqual(report[0]['Status'], 'Existing text retained')

    def test_scanned_pdf_without_ocr_fails_clearly(self):
        with fitz.open() as doc:
            doc.new_page()
            data = doc.tobytes()
        with patch('pdf_tools.ocr.find_tesseract', return_value=None):
            with self.assertRaisesRegex(RuntimeError, 'Tesseract'):
                ocr_pdf(data)

    def test_pipeline_orients_then_highlights_and_custom_updates_do_not_duplicate_ticks(self):
        progress = []
        base, ocr_rows, orientation_rows = prepare_pdf(
            sample_pdf(), lambda *args: progress.append(args))
        first = apply_keywords(base, ['Ceramic', 'Tile'], [])
        second = apply_keywords(base, ['Ceramic', 'Tile'], ['CustomWord', 'ceramic'])
        repeated = apply_keywords(base, ['Ceramic', 'Tile'], ['CustomWord', 'ceramic'])
        self.assertEqual(first['counts'], {'Ceramic': 2, 'Tile': 1})
        self.assertEqual(second['counts'], {'Ceramic': 2, 'Tile': 1, 'CustomWord': 1})
        for result in (second, repeated):
            with fitz.open(stream=result['pdf'], filetype='pdf') as doc:
                self.assertEqual(doc[0].rotation, 0)
                ticks = [d for d in doc[0].get_drawings() if d['type'] == 's']
                self.assertEqual(len(ticks), 3)
                self.assertTrue(all(tick['color'] == (1, 0, 0) for tick in ticks))
                custom_hit = doc[0].search_for('CustomWord')[0]
                self.assertFalse(any(tick['rect'].intersects(custom_hit) for tick in ticks))
                self.assertTrue(any(annot.rect.contains(custom_hit) for annot in doc[0].annots()))
        self.assertEqual(orientation_rows[0]['Status'], 'Rotated')
        self.assertTrue(progress)

    def test_custom_only_keywords_highlight_without_ticks(self):
        result = apply_keywords(sample_pdf(0), [], ['CustomWord', 'customword'])
        self.assertEqual(result['counts'], {'CustomWord': 1})
        with fitz.open(stream=result['pdf'], filetype='pdf') as doc:
            self.assertEqual(len(list(doc[0].annots())), 1)
            self.assertFalse(any(d['type'] == 's' for d in doc[0].get_drawings()))

    def test_password_protected_pdf_has_clear_error(self):
        with fitz.open(stream=sample_pdf(), filetype='pdf') as doc:
            encrypted = doc.tobytes(encryption=fitz.PDF_ENCRYPT_AES_256,
                                   owner_pw='owner', user_pw='secret')
        with self.assertRaisesRegex(ValueError, 'password'):
            ocr_pdf(encrypted)

    def test_workflow_custom_keywords_reuse_prepared_pdf_and_download_without_rerun(self):
        upload = BytesIO(sample_pdf())
        upload.name = 'construction.pdf'
        with patch('streamlit.file_uploader', return_value=upload):
            app = AppTest.from_string('from pdf_tools.workflow import render\nrender()').run()
            app.button(key='workflow_run').click().run()
            self.assertFalse(app.exception)
            self.assertIn('workflow_result', app.session_state)
            base = app.session_state['workflow_prepared']['pdf']
            app.text_area(key='workflow_custom').set_value('CustomWord\nCeramic').run()
            with patch('pdf_tools.workflow.prepare_pdf', side_effect=AssertionError('OCR repeated')):
                app.button(key='workflow_apply_custom').click().run()
                self.assertFalse(app.exception)
            self.assertEqual(app.session_state['workflow_prepared']['pdf'], base)
            self.assertEqual(app.session_state['workflow_result']['counts']['CustomWord'], 1)
            self.assertTrue(app.download_button[0].proto.ignore_rerun)
        with patch('streamlit.file_uploader', return_value=None):
            app.run()
            self.assertFalse(app.exception)
            self.assertNotIn('workflow_result', app.session_state)

    def test_preset_button_populates_the_standalone_highlighter(self):
        app = AppTest.from_string('from pdf_tools.highlighter import render\nrender()').run()
        app.button[0].click().run()
        self.assertFalse(app.exception)
        self.assertEqual(app.text_area(key='highlighter_words').value.splitlines(), list(PRESET_KEYWORDS))

    def test_ocr_layer_stays_aligned_with_cropped_and_rotated_pages(self):
        with fitz.open() as doc:
            page = doc.new_page(width=500, height=600)
            page.draw_rect(fitz.Rect(150, 200, 280, 225), color=(0, 0, 0))
            page.set_cropbox(fitz.Rect(50, 100, 450, 550))
            page.set_rotation(90)
            original = page.get_pixmap().samples
            data = doc.tobytes()
        with fitz.open() as layer:
            page = layer.new_page(width=400, height=450)
            page.insert_text((100, 120), 'Ceramic Tile', render_mode=3)
            overlay = layer.tobytes()
        # Replace only external recognition; test real PDF overlay and geometry.
        with patch('pdf_tools.ocr.find_tesseract', return_value='tesseract'), \
                patch('pdf_tools.ocr.recognize_page', return_value=overlay):
            out, _ = ocr_pdf(data)
        with fitz.open(stream=out, filetype='pdf') as doc:
            page = doc[0]
            self.assertEqual(page.rotation, 90)
            self.assertEqual(page.get_pixmap().samples, original)
            self.assertAlmostEqual(page.search_for('Ceramic')[0].x0, 100, places=1)

    def test_timeout_on_page_66_retries_and_finishes_large_pdf(self):
        with fitz.open() as doc:
            for index in range(401):
                page = doc.new_page(width=300, height=400)
                if index != 65:
                    page.insert_text((50, 50), 'Ceramic Tile')
                else:
                    page.set_rotation(90)
            data = doc.tobytes()
            original = doc[65].get_pixmap().samples
        sizes = []

        def recognize(command, **kwargs):
            image = fitz.Pixmap(command[1])
            sizes.append((image.width, image.height))
            self.assertGreaterEqual(kwargs['timeout'], 300)
            if len(sizes) == 1:
                raise subprocess.TimeoutExpired(command, kwargs['timeout'])
            with fitz.open() as layer:
                page = layer.new_page(width=300, height=400)
                page.insert_text((50, 50), 'Recovered Ceramic', render_mode=3)
                Path(command[2]).with_suffix('.pdf').write_bytes(layer.tobytes())
            return subprocess.CompletedProcess(command, 0, '', '')

        progress = []
        with patch('pdf_tools.ocr.find_tesseract', return_value='tesseract'), \
                patch('pdf_tools.ocr.subprocess.run', side_effect=recognize):
            out, rows = ocr_pdf(data, lambda *args: progress.append(args))
        self.assertEqual(len(rows), 401)
        self.assertEqual(progress[-1], (1.0, 401, 401))
        self.assertEqual(len(sizes), 2)
        self.assertLess(sizes[1][0], sizes[0][0])
        self.assertLess(sizes[1][1], sizes[0][1])
        with fitz.open(stream=out, filetype='pdf') as doc:
            self.assertEqual(doc.page_count, 401)
            self.assertEqual(doc[65].rotation, 90)
            self.assertEqual(doc[65].get_pixmap().samples, original)
            self.assertIn('Recovered Ceramic', doc[65].get_text())
            self.assertIn('Ceramic Tile', doc[400].get_text())

    def test_ocr_failure_does_not_return_an_incomplete_pdf(self):
        with fitz.open() as doc:
            doc.new_page()
            data = doc.tobytes()
        with patch('pdf_tools.ocr.find_tesseract', return_value='tesseract'), \
                patch('pdf_tools.ocr.subprocess.run', side_effect=subprocess.TimeoutExpired('tesseract', 120)):
            with self.assertRaisesRegex(RuntimeError, 'page 1.*both OCR attempts'):
                ocr_pdf(data)


@unittest.skipUnless(find_tesseract(), 'Tesseract is required for real scanned-PDF checks')
class LiveOCRTests(unittest.TestCase):
    def test_scans_all_quarter_turns_remain_aligned_and_become_searchable(self):
        with fitz.open() as source:
            page = source.new_page()
            for line in range(26):
                page.insert_text((50, 50 + 24 * line),
                                 'Ceramic Tile Concrete Waterproofing Porcelain Wood', fontsize=14)
            image = page.get_pixmap(dpi=150).tobytes('png')
        with fitz.open() as scanned:
            for rotation in (0, 90, 180, 270):
                page = scanned.new_page()
                page.insert_image(page.rect, stream=image)
                page.set_rotation(rotation)
            scanned_bytes = scanned.tobytes()
            original_renders = [page.get_pixmap().samples for page in scanned]
        searchable, rows = ocr_pdf(scanned_bytes)
        with fitz.open(stream=searchable, filetype='pdf') as doc:
            self.assertEqual([page.rotation for page in doc], [0, 90, 180, 270])
            self.assertEqual([page.get_pixmap().samples for page in doc], original_renders)
            self.assertTrue(all(len(page.search_for('Ceramic')) == 26 for page in doc))
        base, _, orientations = prepare_pdf(scanned_bytes)
        with fitz.open(stream=base, filetype='pdf') as doc:
            self.assertEqual([page.rotation for page in doc], [0, 0, 0, 0])
        result = apply_keywords(base, ['Ceramic'], ['Wood'])
        self.assertEqual(result['counts'], {'Ceramic': 104, 'Wood': 104})

    def test_mixed_page_adds_scanned_text_without_duplicating_native_text(self):
        with fitz.open() as source:
            page = source.new_page(width=500, height=250)
            for line in range(8):
                page.insert_text((20, 30 + 25 * line), 'Ceramic Tile Concrete Wood', fontsize=16)
            image = page.get_pixmap(dpi=150).tobytes('png')
        with fitz.open() as doc:
            page = doc.new_page()
            page.insert_text((50, 50), 'Waterproofing Alternate Addendum', fontsize=14)
            page.insert_image(fitz.Rect(40, 150, 540, 400), stream=image)
            original = page.get_pixmap().samples
            data = doc.tobytes()
        out, _ = ocr_pdf(data)
        with fitz.open(stream=out, filetype='pdf') as doc:
            self.assertEqual(doc[0].get_pixmap().samples, original)
            self.assertEqual(len(doc[0].search_for('Waterproofing')), 1)
            self.assertEqual(len(doc[0].search_for('Ceramic')), 8)


if __name__ == '__main__':
    unittest.main()
