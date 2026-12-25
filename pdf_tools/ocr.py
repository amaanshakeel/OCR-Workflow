"""Add a searchable, invisible OCR layer while retaining original PDF content."""

import hashlib
from pathlib import Path
import subprocess
import tempfile

import pymupdf as fitz
import streamlit as st

from pdf_tools.orientation import find_tesseract


def recognize_page(page, executable):
    """Retry slow pages with a smaller OCR image; preserve the original PDF."""
    for dpi, max_pixels in ((300, 6000), (150, 3000)):
        try:
            return _recognize_page_attempt(page, executable, dpi, max_pixels)
        except subprocess.TimeoutExpired as exc:
            if dpi == 150:
                raise RuntimeError(
                    'This page exceeded 300 seconds in both OCR attempts '
                    '(full resolution and reduced resolution). '
                    'Inspect this page for a damaged or unusually complex scan.'
                ) from exc


def _recognize_page_attempt(page, executable, target_dpi, max_pixels):
    """OCR the unrotated canvas so the new text aligns with PDF coordinates."""
    scale = min(target_dpi / 72, max_pixels / max(page.rect.width, page.rect.height))
    pixmap = page.get_pixmap(matrix=fitz.Matrix(scale, scale),
                            colorspace=fitz.csRGB, alpha=False, annots=False)
    dpi = max(1, round(scale * 72))
    pixmap.set_dpi(dpi, dpi)
    # Keep existing text in the output, but mask it in the OCR input to avoid
    # recognizing it twice. This also supports pages mixing native text/scans.
    for block in page.get_text('dict', flags=0)['blocks']:
        for line in block.get('lines', []):
            for span in line['spans']:
                if span['text'].strip():
                    rect = (fitz.Rect(span['bbox']) * fitz.Matrix(scale, scale)).irect
                    pixmap.set_rect(rect & pixmap.irect, (255, 255, 255))

    with tempfile.TemporaryDirectory(prefix='pdf-searchable-') as folder:
        image = Path(folder) / 'page.png'
        output = Path(folder) / 'recognized'
        pixmap.save(str(image))
        try:
            completed = subprocess.run(
                [executable, str(image), str(output), '-l', 'eng', '--psm', '1',
                 '-c', 'textonly_pdf=1', 'pdf'],
                capture_output=True, text=True, encoding='utf-8', errors='replace',
                timeout=300, check=False,
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
            )
        except OSError as exc:
            raise RuntimeError('Tesseract could not start. Check its installation.') from exc
        pdf_path = output.with_suffix('.pdf')
        if completed.returncode or not pdf_path.is_file():
            detail = completed.stderr.strip()[-1000:]
            raise RuntimeError(f'Tesseract OCR failed. Check the eng and osd models. {detail}')
        return pdf_path.read_bytes()


def ocr_pdf(pdf_bytes, progress_cb=None):
    """Retain searchable text; OCR scan/outlined content without changing orientation."""
    rows = []
    executable = find_tesseract()
    with fitz.open(stream=pdf_bytes, filetype='pdf') as doc:
        if doc.needs_pass:
            raise ValueError('This PDF is password protected.')
        if not doc.page_count:
            raise ValueError('This PDF has no pages.')
        for index, page in enumerate(doc):
            has_text = bool(page.get_text().strip())
            # Pure text/vector PDFs already have searchable text. Image content
            # still needs recognition even when the page has native labels.
            if has_text and not page.get_image_info():
                status = 'Existing text retained'
            else:
                if not executable:
                    raise RuntimeError('Tesseract OCR is required for scanned pages. '
                                       'Install Tesseract with the eng and osd models, then restart the app.')
                rotation = page.rotation
                try:
                    page.set_rotation(0)
                    recognized = recognize_page(page, executable)
                    with fitz.open(stream=recognized, filetype='pdf') as layer:
                        if layer.page_count != 1:
                            raise RuntimeError('OCR returned an unexpected number of pages.')
                        if layer[0].get_text().strip():
                            page.show_pdf_page(page.rect, layer, 0, keep_proportion=False)
                            status = 'OCR text added'
                        else:
                            status = 'Existing text retained' if has_text else 'No text detected'
                except Exception as exc:
                    raise RuntimeError(f'OCR failed on page {index + 1}: {exc}') from exc
                finally:
                    page.set_rotation(rotation)
            rows.append({'Page': index + 1, 'Status': status})
            if progress_cb:
                progress_cb((index + 1) / doc.page_count, index + 1, doc.page_count)
        return doc.tobytes(garbage=2, deflate=True), rows


def render():
    st.title('Searchable PDF / OCR')
    st.caption('Add searchable English text to scans while keeping the original page appearance.')
    uploaded = st.file_uploader('Upload PDF', type=['pdf'], key='ocr_upload')
    if not find_tesseract():
        st.warning('Scanned PDFs need Tesseract with the eng and osd models. '
                   'See the OCR setup instructions in README.md.')
    data = uploaded.getvalue() if uploaded is not None else None
    source = (uploaded.name, hashlib.sha256(data).hexdigest()) if data is not None else None
    result = st.session_state.get('ocr_result')
    if result and result['source'] != source:
        st.session_state.pop('ocr_result', None)
        result = None
    if st.button('Make PDF searchable', disabled=uploaded is None, type='primary'):
        st.session_state.pop('ocr_result', None)
        result = None
        bar = st.progress(0.0, text='Preparing OCR…')
        try:
            output, rows = ocr_pdf(data, lambda f, n, total: bar.progress(
                f, text=f'OCR: page {n} of {total}'))
            result = {'source': source, 'pdf': output, 'rows': rows,
                      'name': uploaded.name.rsplit('.', 1)[0] + '_searchable.pdf'}
            st.session_state['ocr_result'] = result
            bar.progress(1.0, text='OCR complete')
        except Exception as exc:
            bar.empty()
            st.error(str(exc))
    if result:
        if any(row['Status'] == 'No text detected' for row in result['rows']):
            st.warning('Some pages have no detected text. Review these before searching.')
        st.download_button('Download searchable PDF', result['pdf'], result['name'],
                           'application/pdf', key='ocr_download', on_click='ignore')
        st.dataframe(result['rows'], hide_index=True, width='stretch')
