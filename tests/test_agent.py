import csv
import json
from types import SimpleNamespace as NS

import pytest

from event_desk.agent import TOOLS, Desk, ScriptedModel, run
from event_desk.checks import clean_and_verify, explain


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


INVITED = ("Anele Dube", "anele@contoso.example")


def check_one(clicked=None, claimed="no reply", body=None):
    """One invited guest: what they clicked, what the AI claimed and what their own email says."""
    name, email = INVITED
    calendar = [{"id": "calendar:E1", "attendees": [
        {"email": email, "name": name, **({"clicked": clicked} if clicked else {})}]}]
    emails = [{"id": "email:M1", "from": email, "subject": "", "body": body}] if body else []
    record = {"name": name, "email": email, "status": claimed, "sources": ["calendar:E1"]}
    person, = clean_and_verify([record], calendar, emails, {"contoso.example": "Contoso Ltd"})
    return person["status"], person["flags"], explain([person], 1)


@pytest.mark.parametrize("clicked, claimed, body, status, flag", [
    ("yes", "no reply", None, "attending", None),
    ("no", "no reply", None, "declined", None),
    ("maybe", "no reply", None, "no reply", "they clicked Maybe on the invite"),
    ("yes", "declined", None, "attending", "'declined' corrected: they clicked Yes on the invite"),
    ("yes", "attending", "I will be there", "attending", None),
    ("maybe", "attending", "I will be there", "attending", None),
    ("yes", "declined", "I can't make it", "declined", "they clicked Yes on the invite, but the email was read as declined"),
    ("yes", "no reply", "What time is it?", "attending", "they replied, but the reply was not used")])
def test_a_click_on_the_invite_counts(clicked, claimed, body, status, flag):
    found, flags, checks = check_one(clicked, claimed, body)
    assert (found, flags) == (status, [flag] if flag else [])
    assert not flag or any(flag in row["Result"] for row in checks)  # every flag is explained


NO, YES = "their email may say no, please read it", "their email may say yes, please read it"


@pytest.mark.parametrize("claimed, body, flag", [
    ("attending", "Sorry, I can\u2019t make it this time", NO),
    ("attending", "Unfortunately I won't be able to come", NO),
    ("attending", "I am unable to attend.", NO),
    ("declined", "Yes please, I will be there", YES),
    ("declined", "Count me in", YES),
    ("declined", "Sorry, I can't make it", None),
    ("attending", "I'll be there, I can't wait! I can't eat nuts.", None),
    ("attending", "Sorry for the late reply. Yes, count me in.", None),
    ("attending", "Yes!\n\nOn Mon, 4 Jan 2027, Events wrote:\n> Tell us if you can't make it", None)])
def test_a_misread_email_is_flagged(claimed, body, flag):
    status, flags, checks = check_one(None, claimed, body)
    assert (status, flags) == (claimed, [flag] if flag else [])
    assert not flag or any(flag in row["Result"] for row in checks)


EARLY, LATE = "2026-12-01T08:00:00+00:00", "2026-12-09T08:00:00+00:00"
COMING, NOT_COMING = "Yes, I will be there.", "Sorry, I can't make it any more."
NEWEST, UNDATED = "they sent 2 emails, the newest answer counts", "they sent 2 emails and a date is missing, please read them"


def two_emails(first, second, *claims, dates=(EARLY, LATE)):
    """One guest, two emails of their own. Gmail lists the newest first, so the order here is reversed."""
    name, email = INVITED
    calendar = [{"id": "calendar:E1", "attendees": [{"email": email, "name": name}]}]
    emails = [{"id": f"email:M{n}", "from": email, "date": date, "subject": "", "body": body}
              for n, date, body in ((2, dates[1], second), (1, dates[0], first))]
    records = [{"name": name, "email": email, "status": status, "dietary": diet, "sources": ["calendar:E1", *ids]}
               for status, diet, *ids in claims]
    person, = clean_and_verify(records, calendar, emails, {"contoso.example": "Contoso Ltd"})
    assert all(any(f in row["Result"] for row in explain([person], 1)) for f in person["flags"])
    return person


@pytest.mark.parametrize("first, second, claimed, flags", [
    (COMING, NOT_COMING, "declined", [NEWEST]),
    (NOT_COMING, COMING, "attending", [NEWEST]),
    (COMING, NOT_COMING, "attending", [NEWEST, NO]),  # the AI used the old email
    (NOT_COMING, COMING, "declined", [NEWEST, YES]),
    (COMING, "Where do I park?", "attending", [NEWEST]),  # a question does not undo the yes
    (NOT_COMING, "Please send me the slides.", "attending", [NEWEST, NO])])
def test_the_newest_answer_counts(first, second, claimed, flags):
    person = two_emails(first, second, (claimed, "", "email:M1", "email:M2"))
    assert (person["status"], person["flags"]) == (claimed, flags)


@pytest.mark.parametrize("order", [1, -1])
def test_two_rows_for_one_guest_keep_the_newest_email(order):
    claims = [("attending", "", "email:M1"), ("declined", "", "email:M2")][::order]
    person = two_emails(COMING, NOT_COMING, *claims)
    assert (person["status"], person["flags"][-1]) == ("declined", NEWEST)
    assert "sources disagree about attendance" not in person["flags"]


@pytest.mark.parametrize("order", [1, -1])
def test_the_newest_dietary_need_is_kept(order):
    claims = [("attending", "vegetarian", "email:M1"), ("attending", "vegan", "email:M2")][::order]
    assert two_emails("Yes. Vegetarian.", "Yes. Vegan now.", *claims)["dietary"] == "vegan"


def test_without_dates_nothing_is_guessed():
    claims = ("attending", "", "email:M1"), ("declined", "", "email:M2")
    assert UNDATED in two_emails(COMING, NOT_COMING, *claims, dates=("", LATE))["flags"]
    assert "sources disagree about attendance" in two_emails(COMING, NOT_COMING, *claims, dates=("", ""))["flags"]
