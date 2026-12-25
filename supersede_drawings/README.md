# Supersede Drawings

Run from this folder using the existing Toolkit virtual environment:

```powershell
..\venv\Scripts\python.exe -m streamlit run app.py --server.port 8502
```

For a separate Python environment, install the packages in `requirements.txt`.
Tesseract with English language data is optional for native PDF text and needed
for OCR of scanned fields. Set `TESSERACT_CMD` if Tesseract is installed outside
the usual Windows location or PATH.

Upload the current set and incoming set. Draw one tight box around the drawing
number and check the proposed pairs. Use manual pairing for ambiguous matches,
unreadable scans, and other exceptions. Confirm that the incoming sheets are
the intended replacements. The same area is used on both sets, so the drawing
numbers should share the same placement.

The exported set includes each approved revision directly before its
predecessor, which receives a page-spanning diagonal red SUPERSEDE stamp.
The incoming PDF is also the source for a separate
download of unpaired sheets.

Existing bookmarks and internal links still point to their original pages,
including pages that receive a stamp. Cross-page links inside incoming
drawings may be lost when pages are inserted individually.

Copy Markups supports common editable annotations on sheets with the same
displayed size and rotation. Styling may vary, and skipped annotations are
reported at export. Flattened content stays on the original page.

Run the regression tests from this folder:

```powershell
..\venv\Scripts\python.exe -B -m unittest discover -s tests -v
```
