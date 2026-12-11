"""Smoke test: the dashboard renders every tab from the committed CSVs without errors."""

from __future__ import annotations

from streamlit.testing.v1 import AppTest

from attribution_etl.config import PROJECT_ROOT


def test_dashboard_renders_without_errors():
    app = AppTest.from_file(str(PROJECT_ROOT / "app" / "streamlit_app.py"), default_timeout=60)
    app.run()
    assert not app.exception
    assert [t.label for t in app.tabs] == [
        "Channel Performance",
        "Attribution Models",
        "Funnel & Campaigns",
        "Pipeline",
    ]


def test_switching_the_model_updates_the_page():
    app = AppTest.from_file(str(PROJECT_ROOT / "app" / "streamlit_app.py"), default_timeout=60)
    app.run()
    app.radio[0].set_value("First touch").run()
    assert not app.exception
