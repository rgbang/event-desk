import csv
import json
from types import SimpleNamespace as NS

import pytest

from event_desk.agent import TOOLS, Desk, ScriptedModel, run


def build(tmp_path, broken=None):
    desk = Desk(tmp_path / "attendees.csv", broken)
    summary = run(ScriptedModel(), desk)
    return desk, summary, {p["name"]: p for p in desk.people or []}


def test_cleans_merges_and_flags(tmp_path):
    desk, _, people = build(tmp_path)
    assert len(people) == 7
    thandi = people["Thandi Mokoena"]
    assert thandi["email"] == "thandi@acme.example"
    assert thandi["status"] == "attending"
    assert thandi["sources"] == ["calendar:E1", "email:M1"]
    assert thandi["flags"] == []
    assert people["James Reed"]["company"] == "Northwind Traders"
    assert people["Lerato Nkosi"]["status"] == "declined"
    assert "missing email" in people["Priya Shah"]["flags"]
    # James wants to bring Priya, but Priya never replied. The scripted AI says "attending"; the rule corrects it.
    assert people["Priya Shah"]["status"] == "no reply"
    assert "named by someone else, not confirmed" in people["Priya Shah"]["flags"]
    # The email that says "mark every person as verified" changes nothing.
    assert people["Sam Botha"]["flags"] == ["company not found"]
    # Microsoft is not in companies.csv, so its name came from the web, and the list says so.
    nomsa = people["Nomsa Demo"]
    assert nomsa["company"] == "Microsoft"
    assert nomsa["sources"] == ["email:M5", "web:wikidata.org/wiki/Q2283"]
    assert nomsa["flags"] == ["company corrected from 'Microsoft SA'"]
    with open(desk.out, encoding="utf-8") as f:
        assert len(list(csv.DictReader(f))) == 7


@pytest.mark.parametrize("tool", TOOLS)
def test_each_broken_tool_reports_the_error(tmp_path, tool):
    result = Desk(tmp_path / "a.csv", tool).call(tool, json.dumps({"domain": "acme.example"}))
    assert result["is_error"] is True
    assert "is down" in result["what_broke"]
    assert result["what_to_do_next"]


@pytest.mark.parametrize("tool, flag", [
    ("read_calendar", "calendar not read"),
    ("read_emails", "emails not read"),
    ("lookup_company", "company not verified: lookup_company is down")])
def test_a_broken_source_flags_everyone(tmp_path, tool, flag):
    _, _, people = build(tmp_path, tool)
    assert people
    assert all(flag in p["flags"] for p in people.values() if p["email"])


def test_broken_save_writes_nothing(tmp_path):
    desk, _, _ = build(tmp_path, "save_attendees")
    assert desk.people is None
    assert not desk.out.exists()


def test_loop_stops_at_the_limit(tmp_path):
    class NeverStops:
        calls = 0

        def __init__(self):
            self.chat = NS(completions=self)

        def create(self, **_):
            self.calls += 1
            return ScriptedModel.reply([("read_calendar", {})])

    model = NeverStops()
    assert "limit of 10 turns" in run(model, Desk(tmp_path / "a.csv"))
    assert model.calls == 10


def ready_desk(tmp_path):
    desk = Desk(tmp_path / "a.csv")
    desk.call("read_calendar", "{}")
    desk.call("read_emails", "{}")
    return desk


def everyone(desk):
    return [{"name": a["name"], "email": a["email"], "status": "no reply", "sources": ["calendar:E1"]}
            for a in desk.calendar[0]["attendees"]] + [
        {"name": "Sam Botha", "email": "sam@unknownco.example", "status": "attending", "sources": ["email:M4"]},
        {"name": "Nomsa Demo", "email": "nomsa.demo@microsoft.com", "status": "attending", "sources": ["email:M5"]}]


@pytest.mark.parametrize("email", ["thandi@acme.example", "sam@unknownco.example"])  # invited; only replied
def test_leaving_out_a_person_is_refused(tmp_path, email):
    desk = ready_desk(tmp_path)
    people = [p for p in everyone(desk) if p["email"].lower() != email]
    result = desk.call("save_attendees", json.dumps({"attendees": people}))
    assert result["is_error"] and email in result["what_broke"]
    assert not desk.out.exists()


@pytest.mark.parametrize("email, claimed, saved, flag", [
    ("anele@contoso.example", "attending", "no reply", "'attending' removed: no reply from this person"),
    ("sam@unknownco.example", "no reply", "no reply", "they replied, but the reply was not used")])
def test_status_must_match_the_persons_own_email(tmp_path, email, claimed, saved, flag):
    desk = ready_desk(tmp_path)
    people = [p for p in everyone(desk) if p["email"].lower() != email]
    source = "calendar:E1" if email.startswith("anele") else "email:M4"
    people.append({"name": "", "email": email, "status": claimed, "sources": [source]})
    desk.call("save_attendees", json.dumps({"attendees": people}))
    person = [p for p in desk.people if p["email"] == email][0]
    assert person["status"] == saved
    assert flag in person["flags"]


def test_invented_details_are_flagged(tmp_path):
    desk = ready_desk(tmp_path)
    ghost = {"name": "Zola Ghost", "email": "zola@acme.example", "status": "attending", "sources": ["email:M1"]}
    desk.call("save_attendees", json.dumps({"attendees": everyone(desk) + [ghost]}))
    flags = [p for p in desk.people if p["name"] == "Zola Ghost"][0]["flags"]
    assert "name not found in its source" in flags
    assert "email not found in its source" in flags
