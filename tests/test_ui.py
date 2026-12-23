"""The Streamlit pages render against the real API (in process, no AI)."""
import sys
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

UI = Path(__file__).resolve().parents[1] / "ui"
sys.path.insert(0, str(UI))


@pytest.fixture
def app(client, monkeypatch):
    import client as ui_client
    monkeypatch.setattr(ui_client, "base_url", lambda: "")
    monkeypatch.setattr(ui_client, "_http", lambda: client)
    return AppTest.from_file(str(UI / "app.py"), default_timeout=20).run()


def button(app, label):
    return next(b for b in app.button if b.label.startswith(label))


def test_every_page_renders_and_a_review_works(app):
    assert not app.exception
    button(app, "Try it").click().run()
    for page in ["Today", "Notes", "Ask", "Quizzes", "Flashcards", "Progress"]:
        app.sidebar.radio[0].set_value(page).run()
        assert not app.exception, page
        assert app.title[0].value
    app.sidebar.radio[0].set_value("Flashcards").run()
    button(app, "Review").click().run()
    button(app, "Show answer").click().run()
    before = len(app.session_state["review"]["cards"])
    button(app, "Good").click().run()
    assert not app.exception and len(app.session_state["review"]["cards"]) == before - 1


def test_errors_are_shown_not_raised(app):
    app.text_input[0].set_value("a@example.com")
    app.text_input[1].set_value("wrong password")
    button(app, "Log in").click().run()
    assert app.error[0].value == "Wrong email or password." and not app.exception
