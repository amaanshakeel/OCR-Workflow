"""One upload: OCR, orientation correction, preset and custom keyword marking."""

import hashlib

import streamlit as st

from pdf_tools.highlighter import highlight_pdf, hex_to_rgb, parse_words
from pdf_tools.keywords import PRESET_KEYWORDS, load_presets
from pdf_tools.ocr import ocr_pdf
from pdf_tools.orientation import orient_pdf, page_preview, find_tesseract


def prepare_pdf(pdf_bytes, progress_cb=None):
    """Prepare an unmarked PDF once; subsequent keyword passes reuse it."""
    def progress(stage):
        return lambda fraction, page, total: (
            progress_cb(stage, fraction, page, total) if progress_cb else None
        )

    searchable, ocr_rows = ocr_pdf(pdf_bytes, progress('OCR'))
    oriented, orientation_rows = orient_pdf(searchable, progress('Orientation'))
    return oriented, ocr_rows, orientation_rows


def apply_keywords(prepared_pdf, preset_words, custom_words, rgb=(1.0, 0.92, 0.23),
                   progress_cb=None):
    """Rebuild preset highlights/ticks, then add custom highlights without ticks."""
    presets = parse_words('\n'.join(preset_words))
    preset_keys = {word.lower() for word in presets}
    custom = [word for word in parse_words('\n'.join(custom_words))
              if word.lower() not in preset_keys]
    words = presets + custom
    callback = progress_cb or (lambda *args: None)
    output, counts, pages = highlight_pdf(
        prepared_pdf, presets, rgb, True,
        lambda f, n, total: callback(f * 0.5 if custom else f, n, total)
    )
    if custom:
        output, custom_counts, custom_pages = highlight_pdf(
            output, custom, rgb, False,
            lambda f, n, total: callback(0.5 + f * 0.5, n, total)
        )
        counts.update(custom_counts)
        pages.update(custom_pages)
    return {'pdf': output, 'words': words, 'counts': counts, 'pages': pages,
            'preset_words': list(preset_words), 'custom_words': list(custom_words), 'rgb': rgb}


def render():
    st.title('Automated PDF Workflow')
    st.caption('Upload once → OCR → correct orientation → preset highlights with red ticks → custom highlights.')
    uploaded = st.file_uploader('1. Upload PDF', type=['pdf'], key='workflow_upload')
    if not find_tesseract():
        st.warning('Scanned pages require Tesseract OCR with eng and osd models. '
                   'Text-based PDFs can run now. See README.md for installation.')
    st.subheader('2. Preset keywords')
    st.button('Load preset keywords', key='workflow_load_presets',
              on_click=load_presets, args=('workflow_presets',))
    preset_text = st.text_area('Keywords for the first pass', '\n'.join(PRESET_KEYWORDS),
                               key='workflow_presets', height=220)
    preset_words = parse_words(preset_text)
    st.caption(f'{len(preset_words)} keywords. Matching is case-insensitive; phrases are supported.')
    color = st.color_picker('Highlight colour', '#FFEB3B', key='workflow_colour')
    data = uploaded.getvalue() if uploaded is not None else None
    source = (uploaded.name, hashlib.sha256(data).hexdigest()) if data is not None else None
    if st.session_state.get('workflow_source') != source:
        for key in ('workflow_prepared', 'workflow_result', 'workflow_custom', 'workflow_preview'):
            st.session_state.pop(key, None)
        st.session_state['workflow_source'] = source
    prepared = st.session_state.get('workflow_prepared')
    result = st.session_state.get('workflow_result')

    if st.button('Run OCR → orient → highlight', key='workflow_run', type='primary',
                 disabled=uploaded is None or not preset_words):
        bar = st.progress(0.0, text='Preparing PDF…')
        try:
            if prepared is None:
                def progress(stage, fraction, page, total):
                    offset = 0 if stage == 'OCR' else 0.4
                    bar.progress(offset + fraction * 0.4,
                                 text=f'{stage}: page {page} of {total}')
                base, ocr_rows, orientation_rows = prepare_pdf(data, progress)
                prepared = {'pdf': base, 'ocr_rows': ocr_rows,
                            'orientation_rows': orientation_rows}
                st.session_state['workflow_prepared'] = prepared
            result = apply_keywords(
                prepared['pdf'], preset_words, [], hex_to_rgb(color),
                lambda f, n, total: bar.progress(0.8 + f * 0.2,
                                                text=f'Highlighting: page {n} of {total}')
            )
            st.session_state['workflow_result'] = result
            st.session_state['workflow_custom'] = ''
            bar.progress(1.0, text='Ready — you can now add custom keywords below.')
        except Exception as exc:
            bar.empty()
            st.error(f'Workflow stopped: {exc}')

    if result is None:
        return
    st.subheader('3. Add custom keywords')
    st.caption('Custom keywords are highlighted without ticks. Preset highlights and red ticks stay included; '
               'OCR and orientation are reused. Removing a custom word removes its marks.')
    custom_text = st.text_area('Your additional words or phrases', key='workflow_custom',
                               placeholder='One per line, or separated by commas.', height=125)
    if st.button('Apply custom keywords', key='workflow_apply_custom', type='primary'):
        bar = st.progress(0.0, text='Updating highlights…')
        try:
            result = apply_keywords(
                prepared['pdf'], result['preset_words'], parse_words(custom_text), result['rgb'],
                lambda f, n, total: bar.progress(f, text=f'Highlighting: page {n} of {total}')
            )
            st.session_state['workflow_result'] = result
            bar.progress(1.0, text='Custom keywords applied')
        except Exception as exc:
            bar.empty()
            st.error(f'Could not update highlights: {exc}')

    if preset_words != result['preset_words'] or hex_to_rgb(color) != result['rgb']:
        st.info('Preset keywords or colour changed. Click Run above to apply those changes.')
    if parse_words(custom_text) != result['custom_words']:
        st.info('Custom words changed. Click Apply custom keywords to update the download.')
    review = [row['Page'] for row in prepared['orientation_rows'] if row['Status'] == 'Needs review']
    if review:
        st.warning(f'Orientation could not be determined for {len(review)} page(s). '
                   'These pages were left unchanged; see the report below.')
    if any(row['Status'] == 'No text detected' for row in prepared['ocr_rows']):
        st.warning('OCR found no text on some pages. Matches on these pages may be missing.')
    st.success(f"{sum(result['counts'].values())} occurrences highlighted. Red ticks apply only to preset keywords.")
    st.download_button('Download finished PDF', data=result['pdf'],
                       file_name=uploaded.name.rsplit('.', 1)[0] + '_processed.pdf',
                       mime='application/pdf', key='workflow_download', on_click='ignore', type='primary')
    st.dataframe([
        {'Keyword': word, 'Occurrences': result['counts'][word],
         'Pages': ', '.join(map(str, result['pages'][word]))}
        for word in result['words']
    ], hide_index=True, width='stretch')
    with st.expander('OCR and orientation report'):
        st.dataframe(prepared['ocr_rows'], hide_index=True, width='stretch')
        st.dataframe(prepared['orientation_rows'], hide_index=True, width='stretch')
    page = st.selectbox('Preview finished page', range(len(prepared['ocr_rows'])),
                        format_func=lambda index: f'Page {index + 1}', key='workflow_preview')
    st.image(page_preview(result['pdf'], page), width='stretch')
