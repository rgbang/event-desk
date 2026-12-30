"""Search uses the real embedding model. The AI's replies here are pretend."""
import json
import shutil
from types import SimpleNamespace as NS

import pytest

from event_desk.agent import Desk, ScriptedModel, run
from event_desk.rag import DATA, UNKNOWN, Index, answer


@pytest.fixture(scope="session")
def index(tmp_path_factory):
    folder = tmp_path_factory.mktemp("data")
    for file in ("events.csv", "policies.csv", "companies.csv"):
        shutil.copy(DATA / file, folder)
    run(ScriptedModel(), Desk(folder / "attendees.csv"))
    return Index(folder)


class FakeModel:
    def __init__(self, *replies):
        self.replies, self.prompts = list(replies), []
        self.chat = NS(completions=self)

    def create(self, messages, **_):
        self.prompts.append(messages[-1]["content"])
        return NS(usage=None, choices=[NS(finish_reason="stop", message=NS(content=self.replies.pop(0)))])


@pytest.mark.parametrize("question, expected", [
    ("Who from Acme is coming?", "attendees.csv:2"),
    ("Can I bring someone with me?", "policies.csv:2"),
    ("What if I can no longer make it?", "policies.csv:4"),
    ("Where is the breakfast being held?", "events.csv:2"),
    ("How many people are attending?", "attendees.csv:all rows"),
    ("Who is vegetarian?", "attendees.csv:2"),
    ("What industry is Fabrikam in?", "companies.csv:4"),
    ("Who said no?", "attendees.csv:4"),
    ("Who has not told us their dietary needs?", "attendees.csv:all rows"),
    ("Can we share phone numbers with sponsors?", "policies.csv:5"),
    ("How big is the workshop room?", "events.csv:3"),
    ("Which guests work in banking?", "companies.csv:5")])
def test_search_finds_the_right_row(index, question, expected):
    assert expected in [i for i, _ in index.search(question)]


def test_a_blank_is_shown_as_not_stated(index):
    assert "dietary: not stated" in index.rows["attendees.csv:3"]  # James never mentioned food


def test_missing_dietary_needs_are_counted_in_python(index):
    line = index.rows["attendees.csv:all rows"].split("has not told us: ")[1]
    assert line.startswith("6 (") and "Thandi" not in line


def test_empty_answer_becomes_i_dont_know(index):
    model = FakeModel(json.dumps({"answer": "", "sources": []}))
    assert answer(index, model, "How do volcanoes erupt?") == (UNKNOWN, [])


def test_answer_with_a_real_source_is_kept(index):
    model = FakeModel(json.dumps({"answer": "Yes, one guest.", "sources": ["policies.csv:2"]}))
    assert answer(index, model, "Can I bring a guest?") == ("Yes, one guest.", ["policies.csv:2"])


@pytest.mark.parametrize("sources", [[], ["policies.csv:99"], ["policies.csv:2", "made-up.csv:1"]])
def test_answer_without_a_real_source_is_refused(index, sources):
    model = FakeModel(json.dumps({"answer": "Trust me.", "sources": sources}))
    assert answer(index, model, "Can I bring a guest?") == (UNKNOWN, [])


def test_follow_up_is_rewritten_with_the_conversation(index):
    model = FakeModel("What dietary need does Thandi Mokoena have?",
                      json.dumps({"answer": "Vegetarian.", "sources": ["attendees.csv:2"]}))
    text, _ = answer(index, model, "What do they eat?", [("Who from Acme is coming?", "Thandi Mokoena.")])
    assert text == "Vegetarian."
    assert "Thandi Mokoena" in model.prompts[0]
    assert "What dietary need does Thandi Mokoena have?" in model.prompts[1]
