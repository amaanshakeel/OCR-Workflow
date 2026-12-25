"""Saved construction keywords shared by the highlighter and workflow."""

PRESET_KEYWORDS = (
    'Ceramic', 'Alternate', 'Addendum', 'Waterproofing', 'Carpet Pad',
    'Porcelain', 'Tile', 'Transition', 'Schluter', 'Stainless steel',
    'Nosing', 'Concrete', 'Terrazzo', 'Epoxy', 'Resilient', 'Base',
    'Vinyl', 'Carpet', 'Rugs', 'Wood', 'Acoustic Underlayment', 'Trim',
    'Dilex', 'Jolly', 'Rondec', 'Schiene', 'Quadec', 'Divider Strips', 'Laticrete',
)


def load_presets(widget_key):
    """Streamlit callback: put the saved list into the requested text box."""
    import streamlit as st

    st.session_state[widget_key] = '\n'.join(PRESET_KEYWORDS)
