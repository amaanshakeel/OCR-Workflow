"""PDF Toolkit. Run with: streamlit run app.py"""

import streamlit as st

from pdf_tools import highlighter, orientation, ocr, workflow

st.set_page_config(page_title="PDF Toolkit", page_icon="📄", layout="centered")

st.sidebar.title("📄 PDF Toolkit")
tools = {
    "Automated Workflow": workflow,
    "Word Highlighter": highlighter,
    "Auto Orientation": orientation,
    "Searchable PDF / OCR": ocr,
}
tool = st.sidebar.radio("Choose a tool", list(tools))
st.sidebar.caption("Upload a PDF in the tool you want to use.")

tools[tool].render()
