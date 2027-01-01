import io
import json

import pytest

from event_desk import chat, llm, web

MICROSOFT = [
    {"query": {"search": [{"title": "Q1"}, {"title": "Q2283"}]}},
    {"entities": {
        "Q1": {"labels": {"en": {"value": "Fan page"}}, "claims": {"P856": [
            {"rank": "normal", "mainsnak": {"datavalue": {"value": "https://notmicrosoft.com/"}}}]}},
        "Q2283": {"labels": {"mul": {"value": "Microsoft"}}, "claims": {"P856": [
            {"rank": "normal", "mainsnak": {"datavalue": {"value": "https://www.microsoft.com/"}}}]}}}}]


@pytest.fixture(autouse=True)
def no_real_key(monkeypatch, tmp_path):
    """Tests must never use the real key or spend money."""
    monkeypatch.setattr(llm, "ENV_FILE", tmp_path / ".env")
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)


@pytest.fixture(autouse=True)
def no_real_google(monkeypatch, tmp_path):
    """The chat page must never open the real Google account in a test."""
    monkeypatch.setattr(chat, "TOKEN_FILE", tmp_path / "token.json")


@pytest.fixture(autouse=True)
def fake_web(monkeypatch):
    """Tests must never use the internet. Change fake_web.replies to choose what comes back."""
    replies, calls = list(MICROSOFT), []

    def urlopen(request, timeout):
        calls.append(request.full_url)
        reply = replies[min(len(calls), len(replies)) - 1]
        if isinstance(reply, Exception):
            raise reply
        return io.BytesIO(json.dumps(reply).encode())

    monkeypatch.setattr(web, "urlopen", urlopen)
    # Only web.py stops waiting. Patching time.sleep itself also breaks Streamlit's test runner.
    monkeypatch.setattr(web, "time", type("NoWait", (), {"sleep": staticmethod(lambda _: None)}))
    return type("FakeWeb", (), {"replies": replies, "calls": calls})
