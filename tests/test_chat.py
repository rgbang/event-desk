"""The one chat agent: choosing, building, then answering from the new list. The AI's replies are pretend."""
import json
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from event_desk import chat, llm, rag
from event_desk.agent import TOOLS, ScriptedModel
from event_desk.checks import explain

GOOD_LIST = Path(__file__).parent.parent / "data/attendees.csv"
reply = ScriptedModel.reply


class OneReply:
    def __init__(self, answer):
        self.answer, self.sent = answer, None
        self.chat = self.completions = self

    def create(self, **kwargs):
        self.sent = kwargs
        return self.answer


@pytest.mark.parametrize("calls, expected", [
    ([("build_guest_list", {})], ("build", None)),
    ([("build_guest_list", {"question": ""})], ("build", None)),
    ([("build_guest_list", {"question": "Who is vegetarian?"})], ("build", "Who is vegetarian?")),
    ([("answer_from_files", {"question": "Rewritten?"})], (None, "Original?")),
    ([("answer_from_files", {"question": "Who is vegetarian?"}), ("build_guest_list", {})], ("build", "Who is vegetarian?")),
    ([("answer_from_files", ["odd"]), ("build_guest_list", {})], ("build", "Original?")),
    ([], (None, "Original?")),
    ([("show_guest_list", {})], ("show", None)),
    ([("show_guest_list", {"question": "Who is vegetarian?"})], ("show", "Who is vegetarian?")),
    ([("show_guest_list", {}), ("build_guest_list", {})], ("build", None)),
    ([("made_up_tool", {})], (None, "Original?"))])
def test_the_agent_chooses(calls, expected):
    assert chat.choose(OneReply(reply(calls, "I know this!")), "Original?") == expected


def test_choosing_sees_the_conversation():
    model = OneReply(reply([]))
    chat.choose(model, "yes, do it", [("Is the list new?", "No.")])
    assert "Is the list new?" in json.dumps(model.sent["messages"])


@pytest.mark.parametrize("address, connected, expected", [
    ("localhost", True, True), ("localhost", False, False), (None, True, False), ("0.0.0.0", True, False)])
def test_real_google_needs_this_computer_and_a_connection(address, connected, expected):
    if connected:
        chat.TOKEN_FILE.write_text("{}")
    assert chat.uses_google(address) is expected


@pytest.mark.parametrize("text, names", [
    ("thandi", ["Thandi Mokoena"]), ("Reed, James", ["James Reed"]), ("SAM@unknownco.example", ["Sam Botha"]),
    ("Is Thandi coming?", []), ("zola", []), ("?", []), (" ", [])])
def test_typing_a_name_finds_the_guest(text, names):
    assert [g["name"] for _, g in chat.find_guests(rag.Index(), text)] == names


def test_every_flag_is_explained():
    built = chat.build(None, lambda _: None)
    shown = " ".join(r["Result"] for r in built["checks"])
    flags = [f for p in built["people"] for f in p["flags"]]
    assert flags and all(f in shown for f in flags)
    assert "The AI sent 10 rows, the list has 7 people" in shown


def test_a_check_that_could_not_run_does_not_say_it_passed():
    built = chat.build(None, lambda _: None, broken="read_emails")
    result = next(r["Result"] for r in built["checks"] if r["Check"].startswith("Only a person's own email"))
    assert result == "Could not check: the emails were not read"


def test_a_refused_list_is_reported():
    assert explain([], 0, ["Sam is missing."])[0]["Result"] == "Refused the AI's list: Sam is missing. Then passed"


def test_a_refused_save_is_kept():
    desk = chat.LiveDesk(lambda _: None, "unused.csv")
    desk.call("read_calendar", "{}")
    desk.call("save_attendees", json.dumps({"attendees": []}))
    assert "missing from the list" in desk.refused[0]


def page_with(**address):
    page = AppTest.from_file("../app.py", default_timeout=60)
    for name, value in address.items():
        page.query_params[name] = value
    page.run()
    assert not page.radio and not page.selectbox  # the user never has to choose
    return page


def say(page, text):
    page.chat_input[0].set_value(text).run()
    assert not page.exception
    return page


def test_build_shows_the_list_and_keeps_the_saved_one():
    before = GOOD_LIST.read_bytes()
    page = say(page_with(offline="1"), "Build the guest list")
    assert page.subheader[0].value == "Guest list: 7 people"
    assert len(page.dataframe[0].value) == 7
    assert len(page.table[0].value) == 8
    assert any("stop_reason" in m.value for m in page.markdown)
    assert GOOD_LIST.read_bytes() == before


@pytest.mark.parametrize("tool", TOOLS)
def test_each_broken_tool_is_shown(tool):
    page = say(page_with(offline="1", broken=tool), "Build the guest list")
    assert any(f"{tool} is down" in m.value for m in page.markdown)
    if tool == "save_attendees":
        assert "No new list was saved" in page.error[0].value


def test_builds_are_limited():
    page = page_with(offline="1")
    for _ in range(4):
        say(page, "Build the guest list")
    assert len(page.subheader) == 3
    assert any("at most 3 lists" in m.value for m in page.markdown)


def test_a_question_uses_the_new_list_and_old_answers_keep_their_rows(monkeypatch):
    seen = []

    def answer(index, client, question, history):
        seen.append(index.rows["attendees.csv:2"])
        return "Yes.", ["attendees.csv:2"]

    monkeypatch.setattr(llm, "make_client", lambda: ScriptedModel())
    monkeypatch.setattr(rag, "answer", answer)
    monkeypatch.setattr(chat, "choose", lambda c, m, h: ("build" if m.startswith("Build") else None, None if m == "Build" else m))
    page = page_with(broken="read_emails")  # makes the new list differ from the saved one
    say(page, "First?")
    say(page, "Build and tell me")
    texts = [t.value for t in page.text]
    for old, new in (seen, (texts[0], texts[-1])):
        assert "emails not read" not in old and "emails not read" in new


def test_a_failed_build_hides_the_detail(monkeypatch):
    def fail(*_, **__):
        raise ConnectionError("secret detail")
    monkeypatch.setattr(chat, "run", fail)
    page = say(page_with(offline="1"), "Build the guest list")
    shown = " ".join(e.value for e in page.error)
    assert "ConnectionError" in shown and "secret detail" not in shown


def test_a_typed_name_needs_no_ai():
    page = say(page_with(), "thandi")
    assert any("Thandi Mokoena: attending" in m.value for m in page.markdown)


def numbers(page):
    return {m.label: m.value for m in page.metric}


def test_the_whole_list_is_shown_without_a_build():
    page = say(page_with(offline="1"), "Show me the entire guest list")
    assert page.subheader[0].value == "Guest list: 7 people"
    assert numbers(page) == {"Attending": "4", "Declined": "1", "No reply": "2", "To check": "2"}
    table = page.dataframe[0].value
    assert list(table["Name"]) == [g["name"] for g in rag.Index().guests.values()]
    assert table.set_index("Name").loc["Priya Shah", "Email"] == "Missing"
    assert any("Priya Shah" in m.value and "missing email" in m.value for m in page.markdown)
    assert any("the saved list" in m.value for m in page.markdown)
    assert not page.table  # nothing was built, so there are no build checks to show


def test_the_whole_list_is_the_newest_one():
    page = say(page_with(offline="1", broken="read_emails"), "Build the guest list")
    say(page, "Show me the guest list")
    assert len(page.dataframe) == 2 and page.dataframe[0].value.equals(page.dataframe[1].value)
    assert any("built in this visit" in m.value for m in page.markdown)


def test_a_question_asked_with_the_list_is_answered_too(monkeypatch):
    monkeypatch.setattr(llm, "make_client", lambda: None)
    monkeypatch.setattr(chat, "choose", lambda *_: ("show", "Who is vegetarian?"))
    monkeypatch.setattr(rag, "answer", lambda *_: ("Thandi is.", ["attendees.csv:2"]))
    page = say(page_with(), "Show the list. Who is vegetarian?")
    assert len(page.dataframe) == 1 and any(m.value == "Thandi is." for m in page.markdown)


def test_the_closing_count_is_made_by_code_not_by_the_ai():
    people = [{"status": "attending", "flags": []}, {"status": "attending", "flags": ["missing email"]},
              {"status": "declined", "flags": []}, {"status": "no reply", "flags": []}]
    assert chat.totals(people) == ("The new guest list has 4 people: 2 attending, 1 declined, 1 with no reply. "
                                   "1 to check by hand.")
    built = chat.build(None, lambda line: None)
    assert built["summary"] == chat.totals(built["people"])
