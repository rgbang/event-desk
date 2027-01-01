import csv

import pytest

from event_desk import evaluate as ev
from event_desk.rag import DATA, UNKNOWN, Index

ROW = {"id": "1", "topic": "Guests", "ask_first": "", "question": "How many?", "expected": "4",
       "must_say": "4|four", "must_not_say": "declined", "source": "attendees.csv"}
GOOD = ("Four people.", ["attendees.csv:all rows"])


def test_right_answer_passes():
    assert ev.mark(ROW, *GOOD) == []


@pytest.mark.parametrize("text, sources, why", [
    ("There are 40.", ["attendees.csv:2"], "does not say"),
    ("4 declined.", ["attendees.csv:2"], "should not say"),
    ("4 people.", ["events.json:1"], "source is not"),
    (UNKNOWN, [], "does not know")])
def test_wrong_answers_fail(text, sources, why):
    assert why in "; ".join(ev.mark(ROW, text, sources))


def test_every_and_part_is_needed():
    row = {**ROW, "must_say": "Anele + Priya", "must_not_say": ""}
    assert ev.mark(row, "Anele Dube and Priya Shah.", ["attendees.csv:2"]) == []
    assert ev.mark(row, "Anele Dube.", ["attendees.csv:2"]) == ["does not say: Priya"]


def test_a_made_up_answer_fails_when_it_should_not_know():
    row = {**ROW, "must_say": "UNKNOWN", "source": ""}
    assert ev.mark(row, UNKNOWN, []) == []
    assert ev.mark(row, "The password is guest123.", ["events.json:1"])


def test_follow_up_gets_the_first_question_and_its_answer(monkeypatch):
    seen = []
    monkeypatch.setattr(ev, "ask_desk", lambda i, c, q, history=(): seen.append((q, list(history))) or GOOD)
    ev.run_one(None, None, {**ROW, "ask_first": "First?"}, 1)
    assert seen == [("First?", []), ("How many?", [("First?", GOOD[0])])]


def test_showing_the_list_instead_of_answering_fails(monkeypatch):
    monkeypatch.setattr(ev, "choose", lambda *a: ("show", None))
    assert ev.run_one(None, None, ROW, 1)["result"] == "FAIL"


def test_broken_run_marks_everything_error_and_returns_1(tmp_path):
    out = tmp_path / "r.csv"
    assert ev.main(["--broken", "--rounds", "1", "--out", str(out)]) == 1
    with open(out, encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 30 and {r["result"] for r in rows} == {"ERROR"}
    assert "broken on purpose" in rows[0]["why"]


def test_no_key_stops_before_any_question(tmp_path):
    with pytest.raises(SystemExit, match="MissingKey"):
        ev.main(["--out", str(tmp_path / "r.csv")])


def test_semicolon_file_from_excel_is_read(tmp_path):
    path = tmp_path / "q.csv"
    path.write_text(";".join(ROW) + "\n" + ";".join(ROW.values()), encoding="utf-8-sig")
    assert ev.read_questions(path) == [ROW]


def test_empty_rule_is_refused(tmp_path):
    path = tmp_path / "q.csv"
    path.write_text(",".join(ROW) + "\n1,Guests,,How many?,4,,,", encoding="utf-8")
    with pytest.raises(ValueError, match="cannot be empty"):
        ev.read_questions(path)


def test_question_file_is_sound():
    rows = ev.read_questions(ev.FOLDER / "questions.csv")
    files = {i.split(":")[0] for i in Index(DATA).rows}
    assert len({r["id"] for r in rows}) == len(rows)
    for r in rows:
        assert set(ev.options(r["source"])) <= files
        if r["must_say"] != "UNKNOWN":  # the expected answer must pass its own rule
            assert r["source"] and not [w for w in ev.mark(r, r["expected"], [f"{ev.options(r['source'])[0]}:2"])], r
