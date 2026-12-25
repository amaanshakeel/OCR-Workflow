# PDF Toolkit

Four tools, one Streamlit app:

- **Word Highlighter:** highlight every occurrence of your words, with optional ticks on the matches.
- **Auto Orientation:** detect sideways or upside-down text and automatically rotate individual pages upright. Correctly oriented landscape pages stay landscape.
- **Searchable PDF / OCR:** add an invisible searchable English text layer to scanned pages and scanned areas of mixed pages.
- **Automated Workflow:** upload once, run OCR, correct orientation, highlight the saved keywords with red ticks, then add custom words to the same PDF.

## Automated workflow

1. Choose **Automated Workflow** in the sidebar and upload a PDF.
2. The 29 construction keywords are preloaded. **Load preset keywords** restores the saved list; you can edit it before running.
3. Click **Run OCR → orient → highlight**. The tool runs OCR first, then the existing orientation tool, then the existing highlighter with red ticks enabled.
4. Paste additional words into **Your additional words or phrases** and click **Apply custom keywords**. These words are highlighted **without ticks**; preset keywords keep their red ticks.
5. Review the occurrence counts, page reports, and preview; download the finished PDF.

Custom-word changes reuse the prepared PDF, without repeating OCR or orientation. Highlights are rebuilt from that unmarked PDF, so repeated clicks do not pile up ticks. Keep all desired custom words in the text box: removing a custom word removes its marks when you apply the change. Preset words remain included. A new upload starts a new workflow.

The standalone highlighter also has a **Load preset keywords** button. The saved list lives in `pdf_tools/keywords.py` and can be edited there.

## Run

```powershell
.\venv\Scripts\python.exe -m pip install -r requirements.txt
.\venv\Scripts\python.exe -m streamlit run app.py
```

Choose a tool in the sidebar. In **Auto Orientation**, upload a PDF and click **Detect and fix orientation**. Review the page report and before/after preview, then download the adjusted PDF.

Uploads support files up to **1 GB (1,024 MB) per file** in all tools, including the automated workflow. This limit is configured in `.streamlit/config.toml`. Run Streamlit from the project directory so it loads this configuration, and restart a running server after changing it.

## Scanned PDFs

Text-based PDFs work with the Python requirements alone. For scanned pages, install [Tesseract OCR](https://tesseract-ocr.github.io/tessdoc/Installation.html), including **eng.traineddata** (English recognition) and **osd.traineddata** (orientation detection).

On Windows, one installation option is:

```powershell
winget install --id UB-Mannheim.TesseractOCR --exact
```

Complete the Windows installer, then restart Streamlit. You can confirm the models with `tesseract --list-langs` if Tesseract is on PATH. For a project-local installation, `.tools/tesseract/tesseract.exe` is also detected automatically.

On Windows, the app automatically checks PATH and the standard `C:\Program Files\Tesseract-OCR` installation. If it is installed elsewhere, set the executable location before starting Streamlit:

```powershell
$env:TESSERACT_CMD = 'C:\your\installation\tesseract.exe'
.\venv\Scripts\python.exe -m streamlit run app.py
```

PDFs are processed locally. OCR renders a temporary image for recognition and overlays only the invisible text. Existing text is masked in the OCR input to avoid duplicate recognition on mixed text/image pages. OCR retains the original page rotation; the separate orientation stage follows it. Pure text PDFs retain their existing text without re-recognition. OCR uses up to 300 DPI, capped at 6,000 pixels on the longest edge to limit memory use. Small print on large drawings, unusual layouts, poor scans, and handwriting may require a higher-quality source or manual review. No OCR engine guarantees every word is recognized correctly.

The downloaded PDF retains its original text, images, and annotations. The orientation tool changes page rotation in 90-degree steps; it does not straighten small scan skew angles or rotate individual objects within a page. OCR failures stop the workflow instead of returning a partially processed PDF.

Each page has a five-minute OCR timeout. A page that times out is retried automatically at 150 DPI, capped at 3,000 pixels on the longest edge, with another five minutes allowed. Only the temporary recognition image is reduced; the original PDF images and appearance are preserved. The retry may recognize fewer small-print words. If both attempts time out, the workflow reports the affected page and stops without returning an incomplete PDF.

Blank pages, mixed reading directions, sparse text, low OCR confidence, and unavailable OCR can lead to **Needs review**. These pages remain unchanged; the report explains why. Automatic orientation is an estimate, so check the previews, especially for unusual layouts or vertical writing.

## Files

- `app.py`: application configuration and tool selection.
- `pdf_tools/highlighter.py`: highlighter processing and interface.
- `pdf_tools/orientation.py`: orientation detection, correction, report, and previews.
- `pdf_tools/ocr.py`: searchable OCR processing and interface.
- `pdf_tools/workflow.py`: combined automation and custom keyword updates.
- `pdf_tools/keywords.py`: the saved 29-keyword list.
- `tests/test_workflow.py`: processing, session-state, and live OCR regression checks.

## Verify

```powershell
.\venv\Scripts\python.exe -m unittest discover -s tests -v
```

The real scanned-PDF tests run when Tesseract is installed; otherwise they are explicitly skipped.

Detection uses [PyMuPDF text directions](https://pymupdf.readthedocs.io/en/latest/textpage.html) and, for scans or uncertain text, [Tesseract orientation and script detection](https://tesseract-ocr.github.io/tessdoc/ImproveQuality.html).
