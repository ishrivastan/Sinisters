"""Tests that both pages open in the combined app and on their own.

Run from the project root:
    python -m dashboard.test_app
"""

from streamlit.testing.v1 import AppTest

from dashboard.timeline import ROOT

DASHBOARD = ROOT / "dashboard"
TITLES = {"comparison.py": "Store World", "timeline.py": "Agent timeline"}


def open_app(name):
    return AppTest.from_file(str(DASHBOARD / name), default_timeout=60).run()


def check(app, title):
    assert not app.exception, app.exception
    assert [t.value for t in app.title] == [title]


def main():
    # On their own.
    for name, title in TITLES.items():
        check(open_app(name), title)

    # In the combined app. The comparison is the first page.
    app = open_app("app.py")
    check(app, TITLES["comparison.py"])
    check(app.switch_page("timeline.py").run(), TITLES["timeline.py"])
    check(app.switch_page("comparison.py").run(), TITLES["comparison.py"])
    print("All tests passed.")


if __name__ == "__main__":
    main()
