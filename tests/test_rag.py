"""Search uses the real embedding model. The AI's replies here are pretend."""
import json
import shutil
from types import SimpleNamespace as NS

import pytest

from event_desk.agent import Desk, ScriptedModel, run
from event_desk.rag import DATA, TOTALS, UNKNOWN, Index, answer, join_rankings, rank_by_words, read_records


@pytest.fixture(scope="session")
def index(tmp_path_factory):
    folder = tmp_path_factory.mktemp("data")
    for file in ("events.json", "policies.pdf", "companies.csv"):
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
    ("Can I bring someone with me?", "policies.pdf:2"),
    ("What if I can no longer make it?", "policies.pdf:4"),
    ("Where is the breakfast being held?", "events.json:1"),
    ("How many people are attending?", "attendees.csv:all rows"),
    ("Who is vegetarian?", "attendees.csv:2"),
    ("What industry is Fabrikam in?", "companies.csv:4"),
    ("Who said no?", "attendees.csv:4"),
    ("Who has not told us their dietary needs?", "attendees.csv:all rows"),
    ("Can we share phone numbers with sponsors?", "policies.pdf:5"),
    ("How big is the workshop room?", "events.json:2"),
    ("Which guests work in banking?", "companies.csv:5")])
def test_search_finds_the_right_row(index, question, expected):
    assert expected in [i for i, _ in index.search(question)]


def test_json_and_pdf_are_read_like_a_csv(index):
    assert index.rows["events.json:1"] == (
        "event id: E1; name: Client AI Breakfast; date: 2027-02-18; start time: 08:00; "
        "venue: Harbour Room Cape Town; capacity: 40")
    assert index.rows["policies.pdf:2"] == (  # this rule wraps over two lines in the PDF
        "policy id: P1; topic: Bringing a guest; rule: Each attendee may bring one guest if the guest's name "
        "and email are sent three working days before the event.")
    assert sum(i.startswith("events") for i in index.rows) == 2 and sum(i.startswith("policies") for i in index.rows) == 4


def test_an_unknown_file_type_is_refused(tmp_path):
    with pytest.raises(ValueError, match="use a .csv, .json or .pdf"):
        read_records(tmp_path / "notes.txt")


def test_a_blank_is_shown_as_not_stated(index):
    assert "dietary: not stated" in index.rows["attendees.csv:3"]  # James never mentioned food


def test_missing_dietary_needs_are_counted_in_python(index):
    line = index.rows["attendees.csv:all rows"].split("has not told us: ")[1]
    assert line.startswith("6 (") and "Thandi" not in line


def test_empty_answer_becomes_i_dont_know(index):
    model = FakeModel(json.dumps({"answer": "", "sources": []}))
    assert answer(index, model, "How do volcanoes erupt?") == (UNKNOWN, [])


def test_answer_with_a_real_source_is_kept(index):
    model = FakeModel(json.dumps({"answer": "Yes, one guest.", "sources": ["policies.pdf:2"]}))
    assert answer(index, model, "Can I bring a guest?") == ("Yes, one guest.", ["policies.pdf:2"])


@pytest.mark.parametrize("sources", [[], ["policies.pdf:99"], ["policies.pdf:2", "made-up.csv:1"]])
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


@pytest.fixture(scope="module")
def long_index(tmp_path_factory):
    """Eight vegetarians: more than the three guest rows that search passes on."""
    folder = tmp_path_factory.mktemp("long")
    for file in ("events.json", "policies.pdf", "companies.csv"):
        shutil.copy(DATA / file, folder)
    guests = [(f"Guest{n}", "attending" if n < 6 else "declined", "Vegetarian" if n % 2 else "vegetarian") for n in range(8)]
    guests += [("Halima", "no reply", "halal; no nuts"), ("Quinn", "attending", "")]
    lines = [f'E1,{n},{n.lower()}@x.example,X,{s},"{d}",email:M1,OK' for n, s, d in guests]
    (folder / "attendees.csv").write_text(
        "\n".join(["event_id,name,email,company,status,dietary,sources,flags", *lines]), encoding="utf-8")
    return Index(folder)


def test_every_diet_is_counted_in_python(long_index):
    line = long_index.rows["attendees.csv:all rows"]
    assert ("dietary need vegetarian: 6 attending (Guest0, Guest1, Guest2, Guest3, Guest4, Guest5), "
            "2 declined (Guest6, Guest7), 0 no reply (nobody)") in line
    assert "dietary need halal, no nuts: 0 attending (nobody), 0 declined (nobody), 1 no reply (Halima)" in line
    assert line.endswith("has not told us: 1 (Quinn)")


@pytest.mark.parametrize("question", [
    "Who is vegetarian?", "Which guests can't eat meat?", "How many vegetarians are coming?", "Is there parking?"])
def test_the_whole_list_count_always_reaches_the_ai(long_index, question):
    found = [i for i, _ in long_index.search(question)]
    assert found.count("attendees.csv:all rows") == 1
    assert len([i for i in found if i.startswith("attendees")]) == 4 and len(found) <= 12


@pytest.fixture(scope="module")
def crowd(tmp_path_factory):
    """120 guests who share first names and surnames, 24 of them vegan."""
    folder = tmp_path_factory.mktemp("crowd")
    for file in ("events.json", "policies.pdf", "companies.csv"):
        shutil.copy(DATA / file, folder)
    first = "Thandi James Lerato Anele Priya Sam Nomsa Sipho Zanele Pieter Fatima Aisha".split()
    last = "Mokoena Reed Nkosi Dube Shah Botha Pillay Smith Jacobs Mahlangu".split()
    names = [f"{f} {s}" for f in first for s in last]
    lines = [f'E1,{n},{n.replace(" ", ".").lower()}@acme.example,Acme Ltd,attending,{"" if k % 5 else "vegan"},email:M1,OK'
             for k, n in enumerate(names)]
    (folder / "attendees.csv").write_text(
        "\n".join(["event_id,name,email,company,status,dietary,sources,flags", *lines]), encoding="utf-8")
    return Index(folder)


@pytest.mark.parametrize("name", ["Thandi Dube", "Thandi Smith", "Thandi Jacobs", "Anele Shah", "Anele Smith"])
def test_a_full_name_is_found_in_a_long_list(crowd, name):  # searching by meaning alone missed these five
    row = next(i for i, g in crowd.guests.items() if g["name"] == name)
    assert row in [i for i, _ in crowd.search(f"What does {name} eat?")]


@pytest.mark.parametrize("question, expected", [
    ("What does policy P3 say?", "policies.pdf:4"), ("Where is event E2?", "events.json:2"),
    ("Who is sam@unknownco.example?", "attendees.csv:7"), ("Who can't eat meat?", "attendees.csv:2")])
def test_codes_emails_and_meaning_all_work(index, question, expected):
    assert expected in [i for i, _ in index.search(question)]


@pytest.mark.parametrize("per_file", [1, 3])
def test_counting_does_not_depend_on_how_many_rows_are_fetched(crowd, per_file):
    found = [i for i, _ in crowd.search("How many people are vegan?", per_file)]
    assert TOTALS in found and sum(i.startswith("attendees") for i in found) == per_file + 1
    assert "dietary need vegan: 24 attending" in crowd.rows[TOTALS]


def test_word_ranking_and_joining():
    texts = {"a": "name: Thandi; status: attending", "b": "name: James; status: attending", "c": "name: Sam"}
    assert rank_by_words("Is James attending?", texts) == ["b", "a"]
    assert rank_by_words("Is the?", texts) == [] and rank_by_words("James", {}) == []
    assert join_rankings(["a", "b", "c"], ["b"]) == ["b", "a", "c"]
