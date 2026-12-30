"""Checks where the key comes from. Every key here is fake."""
from types import SimpleNamespace
import pytest

from event_desk import llm


def test_key_is_read_from_the_env_file():
    llm.ENV_FILE.write_text("OPENROUTER_API_KEY=fake-file-key\n", encoding="utf-8")
    assert llm.make_client().api_key == "fake-file-key"


def test_file_saved_by_notepad_with_a_bom_works():
    llm.ENV_FILE.write_text("OPENROUTER_API_KEY=fake-file-key\n", encoding="utf-8-sig")
    assert llm.make_client().api_key == "fake-file-key"


def test_env_file_wins_over_the_computer_setting(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "fake-computer-key")
    llm.ENV_FILE.write_text("OPENROUTER_API_KEY=fake-file-key\n", encoding="utf-8")
    assert llm.make_client().api_key == "fake-file-key"


def test_empty_file_falls_back_to_the_computer_setting(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "fake-computer-key")
    llm.ENV_FILE.write_text("OPENROUTER_API_KEY=\n", encoding="utf-8")
    assert llm.make_client().api_key == "fake-computer-key"


def test_no_key_anywhere_is_reported():
    with pytest.raises(llm.MissingKey, match=".env"):
        llm.make_client()


class CutShort:
    """Pretend model: each reply stops for the next reason in the list."""

    def __init__(self, *reasons):
        self.reasons, self.caps = list(reasons), []
        self.chat = SimpleNamespace(completions=self)

    def create(self, max_tokens, **_):
        self.caps.append(max_tokens)
        return SimpleNamespace(usage=None, choices=[SimpleNamespace(finish_reason=self.reasons.pop(0))])


def test_a_runaway_reply_is_capped_and_asked_once_more():
    model = CutShort("length", "stop")
    assert llm.ask(model, "test").finish_reason == "stop"
    assert model.caps == [llm.MAX_REPLY_TOKENS] * 2


def test_a_second_runaway_reply_is_reported_not_retried_forever():
    model = CutShort("length", "length", "stop")
    assert llm.ask(model, "test").finish_reason == "length"
    assert len(model.caps) == 2
