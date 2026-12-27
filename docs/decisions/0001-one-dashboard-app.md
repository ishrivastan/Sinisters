# 0001: One dashboard app with two pages

Status: accepted, 2026-12-26

**Decision:** `dashboard/app.py` uses Streamlit's `st.navigation` to show `comparison.py` and `timeline.py` as two pages.

**Why:** Reviewers need only one command to see everything. Streamlit runs each page as an ordinary script, so both files still work on their own and neither had to be rewritten.

**Alternative:** Import both files into one script and show them as tabs. Every tab runs on each click, and both files set their own page title and sidebar, so they would get in each other's way.
