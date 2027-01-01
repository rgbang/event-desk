"""Runs the real page without a browser. The AI's reply is pretend."""
from streamlit.testing.v1 import AppTest

from event_desk import chat, llm, rag


def test_page_without_a_key_shows_rows_and_says_so(monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    page = AppTest.from_file("../app.py", default_timeout=60).run()
    page.chat_input[0].set_value("Can I bring a guest?").run()
    assert not page.exception
    assert "not connected" in page.warning[0].value
    assert any("Bringing a guest" in t.value for t in page.text)


def test_page_shows_answer_and_source(monkeypatch):
    monkeypatch.setattr(llm, "make_client", lambda: None)
    monkeypatch.setattr(chat, "choose", lambda client, message, history: (None, message))
    monkeypatch.setattr(rag, "answer", lambda *_: ("Yes, one guest.", ["policies.pdf:2"]))
    page = AppTest.from_file("../app.py", default_timeout=60).run()
    page.chat_input[0].set_value("Can I bring a guest?").run()
    assert not page.exception
    assert any(m.value == "Yes, one guest." for m in page.markdown)
    assert any("policies.pdf, row 2" in m.value for m in page.markdown)


def test_page_reports_a_failure(monkeypatch):
    def fail(*_):
        raise ConnectionError("secret detail")
    monkeypatch.setattr(llm, "make_client", lambda: None)
    monkeypatch.setattr(chat, "choose", lambda client, message, history: (None, message))
    monkeypatch.setattr(rag, "answer", fail)
    page = AppTest.from_file("../app.py", default_timeout=60).run()
    page.chat_input[0].set_value("Hello").run()
    assert "ConnectionError" in page.error[0].value
    assert "secret detail" not in page.error[0].value


def test_visitors_do_not_see_each_others_chat(monkeypatch):
    monkeypatch.setattr(llm, "make_client", lambda: None)
    monkeypatch.setattr(chat, "choose", lambda client, message, history: (None, message))
    monkeypatch.setattr(rag, "answer", lambda *_: ("Yes, one guest.", ["policies.pdf:2"]))
    first = AppTest.from_file("../app.py", default_timeout=60).run()
    second = AppTest.from_file("../app.py", default_timeout=60).run()
    first.chat_input[0].set_value("Can I bring a guest?").run()
    second.run()
    assert len(first.chat_message) == 2
    assert len(second.chat_message) == 0
