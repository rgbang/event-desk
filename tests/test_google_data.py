"""A fake Google that stores what setup adds, so reading it back can be tested with no account."""
import base64
import json
from email import message_from_bytes
from urllib.parse import unquote

import pytest
from google.auth.exceptions import RefreshError

from event_desk import google_data as g
from event_desk.agent import Desk


class Reply:
    def __init__(self, data, status=200):
        self.data, self.status_code, self.ok = data, status, status < 400

    def json(self):
        return self.data


class FakeGoogle:
    def __init__(self):
        self.calendars, self.events, self.labels, self.mail, self.calls = [], [], [], [], []
        self.fail = None

    def request(self, method, url, timeout, params=None, json=None):
        self.calls.append((method, url, params))
        if self.fail:
            return self.fail
        path = unquote(url)
        if path.endswith("/calendarList"):
            return Reply({"items": self.calendars})
        if path.endswith("/calendars"):
            self.calendars.append({"id": "demo@group", **json})
            return Reply(self.calendars[-1])
        if path.endswith("/calendars/demo@group/events"):
            if method == "POST":
                self.events.append({"id": "ev1", **json})
            return Reply({"items": self.events})
        if path.endswith("/labels"):
            if method == "POST":
                self.labels.append({"id": "L1", **json})
                return Reply(self.labels[-1])
            return Reply({"labels": self.labels})
        if path.endswith("/labels/L1"):
            return Reply({"messagesTotal": len(self.mail)})
        if path.endswith("/messages") and method == "POST":
            self.mail.append(json)
            return Reply({"id": "x"})
        if path.endswith("/messages"):
            assert params["labelIds"] == "L1"  # never ask for the rest of the mailbox
            return Reply({"messages": [{"id": str(i)} for i in range(len(self.mail))]})
        mail = message_from_bytes(base64.urlsafe_b64decode(self.mail[int(path.split("/")[-1])]["raw"]))
        body = base64.urlsafe_b64encode(mail.get_payload(decode=True)).decode().rstrip("=")
        return Reply({"id": path.split("/")[-1], "payload": {
            "mimeType": "multipart/alternative", "headers": [{"name": k, "value": v} for k, v in mail.items()],
            "parts": [{"mimeType": "text/html", "body": {"data": "eA"}},
                      {"mimeType": "text/plain", "body": {"data": body}}]}})


@pytest.fixture
def google(monkeypatch):
    fake = FakeGoogle()
    monkeypatch.setattr(g, "read_session", lambda: fake)
    return fake


def sample(name):
    return json.loads((g.ROOT / f"data/sources/{name}.json").read_text(encoding="utf-8"))


def test_what_setup_adds_is_read_back_the_same(google):
    g.setup(google)
    assert g.read_calendar()[0]["attendees"] == sample("calendar")[0]["attendees"]
    keep = ("from", "subject", "body")
    assert [[e[k] for k in keep] for e in g.read_emails()] == [[e[k] for k in keep] for e in sample("emails")]


def test_clicks_on_the_invite_are_read(google):
    g.setup(google)
    guests = google.events[0]["attendees"]
    for guest, answer in zip(guests, ("accepted", "declined", "tentative", "needsAction")):
        guest["responseStatus"] = answer
    assert [a.get("clicked") for a in g.read_calendar()[0]["attendees"]] == ["yes", "no", "maybe", None]


def test_setup_sends_nothing_and_is_safe_twice(google):
    g.setup(google)
    g.setup(google)
    assert len(google.events) == 1 and len(google.mail) == 5
    assert not [url for _, url, _ in google.calls if "send" in url]
    posted = [p for m, url, p in google.calls if m == "POST" and url.endswith("/events")]
    assert posted == [{"sendUpdates": "none"}]


def test_half_finished_setup_is_reported(google):
    g.setup(google)
    google.mail.pop()
    with pytest.raises(ValueError, match="holds 4 emails"):
        g.setup(google)


def test_saved_access_is_read_only():
    assert all(s.endswith(".readonly") for s in g.READ)


def test_missing_label_or_calendar_is_an_error(google):
    with pytest.raises(LookupError):
        g.read_calendar()
    with pytest.raises(LookupError):
        g.read_emails()


def test_too_many_emails_is_refused(google, monkeypatch):
    google.labels.append({"id": "L1", "name": g.LABEL})
    monkeypatch.setattr(google, "request", lambda m, url, **k: Reply(
        {"labels": google.labels} if url.endswith("/labels") else {"messages": [{"id": "0"}], "nextPageToken": "n"}))
    with pytest.raises(ValueError, match="More than 50"):
        g.read_emails()


@pytest.mark.parametrize("tool", ["read_calendar", "read_emails"])
def test_google_failure_reaches_the_agent(google, tmp_path, tool):
    google.fail = Reply({"error": {"message": "API is disabled"}}, 403)
    result = Desk(tmp_path / "a.csv", google=True).call(tool, "{}")
    assert result["is_error"] is True
    assert "403: API is disabled" in result["what_broke"]
    assert result["what_to_do_next"]


def test_not_connected_and_expired_say_what_to_do(monkeypatch, tmp_path):
    monkeypatch.setattr(g, "TOKEN_FILE", tmp_path / "token.json")
    with pytest.raises(PermissionError, match="google_data connect"):
        g.read_session()
    g.TOKEN_FILE.write_text(json.dumps({"refresh_token": "r", "client_id": "c", "client_secret": "s"}))

    def expired(*_):
        raise RefreshError("invalid_grant")

    monkeypatch.setattr(g.Credentials, "refresh", expired)
    with pytest.raises(PermissionError, match="expired"):
        g.read_session()


def test_the_arrival_time_is_gmails_own():
    assert g.arrived({"internalDate": "1798704000000"}) == "2026-12-31T08:00:00+00:00"
    assert g.arrived({}) == ""
