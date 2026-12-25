"""Detect reading direction and rotate PDF pages without rasterizing the output."""

import hashlib
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

import pymupdf as fitz
import streamlit as st


def find_tesseract():
    """Find a configured executable, PATH installation, or common Windows install."""
    configured = os.environ.get('TESSERACT_CMD')
    if configured:
        return shutil.which(configured) or (
            configured if Path(configured).is_file() else None
        )
    executable = shutil.which('tesseract')
    if executable:
        return executable
    local = Path(__file__).resolve().parents[1] / '.tools' / 'tesseract' / 'tesseract.exe'
    if local.is_file():
        return str(local)
    for root in (os.environ.get('ProgramFiles'), os.environ.get('LOCALAPPDATA')):
        if root:
            for relative in ('Tesseract-OCR/tesseract.exe',
                             'Programs/Tesseract-OCR/tesseract.exe'):
                candidate = Path(root) / relative
                if candidate.is_file():
                    return str(candidate)
    return None


def text_orientation(page):
    """Return a clockwise correction only when horizontal text clearly dominates.

    Extracted line directions exclude PDF /Rotate. Account for the displayed
    page rotation before calculating the additional clockwise turn.
    """
    votes = {angle: 0 for angle in (0, 90, 180, 270)}
    total = 0
    for block in page.get_text('dict', flags=0)['blocks']:
        for line in block.get('lines', []):
            weight = sum(sum(char.isalnum() for char in span['text'])
                         for span in line['spans'])
            total += weight
            if line.get('wmode', 0) != 0:
                continue
            dx, dy = line['dir']
            angle = (math.degrees(math.atan2(dy, dx)) + page.rotation) % 360
            nearest = (round(angle / 90) * 90) % 360
            error = abs((angle - nearest + 180) % 360 - 180)
            if error <= 10:
                votes[nearest] += weight
    direction = max(votes, key=votes.get)
    if total < 30 or votes[direction] / total < 0.8:
        return None
    return (-direction) % 360


def ocr_orientation(page, executable):
    """Read the orientation of the rendered page using Tesseract OSD locally."""
    if not executable:
        return None, 'Tesseract OCR is not installed or could not be found.'

    # Bound the raster size for large sheets. Output PDF still retains its
    # original content; this temporary image is used only for detection.
    scale = min(150 / 72, 3000 / max(page.rect.width, page.rect.height))
    pixmap = page.get_pixmap(matrix=fitz.Matrix(scale, scale),
                            colorspace=fitz.csRGB, alpha=False)
    pixmap.set_dpi(max(1, round(scale * 72)), max(1, round(scale * 72)))
    with tempfile.TemporaryDirectory(prefix='pdf-orientation-') as folder:
        image_path = Path(folder) / 'page.png'
        pixmap.save(str(image_path))
        try:
            result = subprocess.run(
                [executable, str(image_path), 'stdout', '--psm', '0', '-l', 'osd'],
                capture_output=True, text=True, encoding='utf-8', errors='replace',
                timeout=30, check=False,
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
            )
        except subprocess.TimeoutExpired:
            return None, 'OCR timed out. Page left unchanged.'
        except OSError:
            return None, 'Tesseract could not start. Check the OCR installation.'

    if result.returncode:
        if 'osd.traineddata' in result.stderr or 'Failed loading language' in result.stderr:
            return None, 'Tesseract needs the osd.traineddata orientation model.'
        return None, 'OCR could not determine orientation; the page may have too little readable text.'
    rotation = re.search(r'^Rotate:\s*(\d+)\s*$', result.stdout, re.MULTILINE)
    confidence = re.search(r'^Orientation confidence:\s*([\d.]+)\s*$',
                           result.stdout, re.MULTILINE)
    if not rotation or not confidence:
        return None, 'OCR did not return a usable orientation.'
    try:
        turn, score = int(rotation[1]), float(confidence[1])
    except ValueError:
        return None, 'OCR did not return a usable orientation.'
    if turn not in (0, 90, 180, 270) or not math.isfinite(score) or score < 10:
        return None, 'OCR orientation confidence is too low. Page left unchanged.'
    return turn, f'OCR orientation confidence: {score:.1f} (not a percentage).'


def orient_pdf(pdf_bytes, progress_cb=None):
    """Inspect every page, apply confident quarter turns, and return bytes/report."""
    executable = find_tesseract()
    rows = []
    with fitz.open(stream=pdf_bytes, filetype='pdf') as doc:
        if doc.needs_pass:
            raise ValueError('This PDF is password protected.')
        if not doc.page_count:
            raise ValueError('This PDF has no pages.')
        for index, page in enumerate(doc):
            original_rotation = page.rotation
            # Scans may contain a misleading invisible OCR layer or a small
            # upright page number. Inspect their visible image content instead.
            visible_bounds = page.rect * page.derotation_matrix
            page_area = visible_bounds.get_area()
            image_dominates = sum(
                (fitz.Rect(info['bbox']) & visible_bounds).get_area()
                for info in page.get_image_info()
            ) > page_area * 0.5
            correction = None if image_dominates else text_orientation(page)
            method = 'Text direction'
            detail = 'Dominant text direction detected.'
            if correction is None:
                method = 'OCR'
                correction, detail = ocr_orientation(page, executable)
            if correction is None:
                status = 'Needs review'
            elif correction == 0:
                status = 'Already upright'
            else:
                page.set_rotation((original_rotation + correction) % 360)
                status = 'Rotated'
            rows.append({
                'Page': index + 1,
                'Status': status,
                'Clockwise correction': correction if correction is not None else 0,
                'Detection': method,
                'Details': detail,
            })
            if progress_cb:
                progress_cb((index + 1) / doc.page_count, index + 1, doc.page_count)
        return doc.tobytes(garbage=2, deflate=True), rows


def page_preview(pdf_bytes, page_number):
    with fitz.open(stream=pdf_bytes, filetype='pdf') as doc:
        page = doc[page_number]
        scale = min(1.2, 900 / max(page.rect.width, page.rect.height))
        return page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False).tobytes('png')


def render():
    st.title('🔄 PDF Auto Orientation')
    st.caption('Find sideways and upside-down pages, then automatically turn their text upright.')
    uploaded = st.file_uploader('Upload PDF', type=['pdf'], key='orientation_upload')
    st.info('Pages already reading upright keep their orientation, including landscape pages. '
            'Uncertain pages are left unchanged and marked for review.')
    if not find_tesseract():
        st.warning('Scanned pages need Tesseract OCR. Text-based PDFs can be processed now.')
        with st.expander('Enable scanned-page detection'):
            st.markdown(
                'Install [Tesseract OCR](https://tesseract-ocr.github.io/tessdoc/Installation.html) '
                'with its **osd.traineddata** model. On Windows, the standard '
                '`C:\\Program Files\\Tesseract-OCR` installation is detected automatically. '
                'For another location, add Tesseract to PATH or set `TESSERACT_CMD` '
                'to the full executable path, then restart the app.'
            )
    data = uploaded.getvalue() if uploaded else None
    fingerprint = hashlib.sha256(data).hexdigest() if data is not None else None
    result = st.session_state.get('orientation_result')
    if result and result['source'] != fingerprint:
        st.session_state.pop('orientation_result', None)
        result = None

    if st.button('Detect and fix orientation', type='primary', disabled=uploaded is None):
        st.session_state.pop('orientation_result', None)
        st.session_state.pop('orientation_preview', None)
        result = None
        bar = st.progress(0.0, text='Inspecting pages…')
        try:
            output, rows = orient_pdf(
                data, lambda fraction, done, total: bar.progress(
                    fraction, text=f'Inspecting page {done} of {total}…'
                )
            )
            result = {'source': fingerprint, 'pdf': output, 'rows': rows,
                      'name': uploaded.name.rsplit('.', 1)[0] + '_oriented.pdf'}
            st.session_state['orientation_result'] = result
            bar.progress(1.0, text='Finished inspecting all pages')
        except Exception as exc:
            bar.empty()
            st.error(f'Could not process the PDF: {exc}')

    if result:
        rows = result['rows']
        rotated = sum(row['Status'] == 'Rotated' for row in rows)
        review = sum(row['Status'] == 'Needs review' for row in rows)
        upright = len(rows) - rotated - review
        st.success(f'{rotated} page(s) rotated · {upright} already upright · {review} need review')
        if review:
            st.warning('Pages marked “Needs review” were not adjusted. Check them before using the PDF.')
        st.download_button('Download adjusted PDF', data=result['pdf'],
                           file_name=result['name'], mime='application/pdf', type='primary',
                           key='orientation_download', on_click='ignore')
        st.dataframe(rows, hide_index=True, width='stretch')
        selected = st.selectbox('Preview page', range(len(rows)),
                                format_func=lambda index: f'Page {index + 1}',
                                key='orientation_preview')
        before, after = st.columns(2)
        with before:
            st.image(page_preview(data, selected), caption='Before', width='stretch')
        with after:
            st.image(page_preview(result['pdf'], selected), caption='After', width='stretch')
