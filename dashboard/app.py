"""The whole dashboard in one app, with a page for each view.

Run from the project root:
    python -m streamlit run dashboard/app.py

Both pages are ordinary scripts, so each one can still be run on its own.
"""

import streamlit as st

# Paths are relative to this file. Streamlit runs only the page that is open.
PAGES = [
    st.Page("comparison.py", title="Agent comparison", icon="📊", default=True),
    st.Page("timeline.py", title="Run timeline", icon="🕒"),
    st.Page("interruptions.py", title="Mid-answer stop", icon="⚡"),
]

st.navigation(PAGES).run()
