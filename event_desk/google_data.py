"""Reads the demo event from Google Calendar and its replies from Gmail.

python -m event_desk.google_data setup      once: adds the made-up calendar and emails (sends nothing)
python -m event_desk.google_data connect    click Allow; saves read-only access in token.json
python -m event_desk.google_data check      shows what the app can see; uses no AI

Google's permission covers the whole mailbox. The limit to one label and one calendar is made here, in code.
"""
import argparse
import base64
import json
import sys
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import parseaddr
from pathlib import Path
from urllib.parse import quote

from google.auth.exceptions import RefreshError
from google.auth.transport.requests import AuthorizedSession, Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow

ROOT = Path(__file__).parent.parent
CLIENT_FILE, TOKEN_FILE = ROOT / "credentials.json", ROOT / "token.json"
LABEL, CALENDAR = "event-desk-demo", "Event Desk Demo"
MAX_EMAILS = 50
# What a guest clicked on the invite. Google says "needsAction" when they clicked nothing.
CLICKS = {"accepted": "yes", "declined": "no", "tentative": "maybe"}
GMAIL = "https://gmail.googleapis.com/gmail/v1/users/me"
CAL = "https://www.googleapis.com/calendar/v3"
AUTH = "https://www.googleapis.com/auth/"
READ = [AUTH + "gmail.readonly", AUTH + "calendar.readonly"]
# Only for setup, and never saved: add emails without sending, and change only calendars this app made.
WRITE = [AUTH + "gmail.insert", AUTH + "gmail.labels", AUTH + "calendar.app.created", AUTH + "calendar.readonly"]
CONNECT = "Run: python -m event_desk.google_data connect"


def sign_in(scopes):
    if not CLIENT_FILE.exists():
        raise FileNotFoundError("credentials.json is missing. Put it next to app.py.")
    flow = InstalledAppFlow.from_client_secrets_file(str(CLIENT_FILE), scopes)
    try:
        return flow.run_local_server(port=0, prompt="consent", timeout_seconds=600)
    except Warning as error:  # the library raises this when a permission box was left unticked
        raise PermissionError("Not every permission was ticked. Run it again and tick every box.") from error


def read_session():
    if not TOKEN_FILE.exists():
        raise PermissionError(f"Google is not connected yet. {CONNECT}")
    creds = Credentials.from_authorized_user_file(str(TOKEN_FILE), READ)
    if not creds.valid:
        try:
            creds.refresh(Request())
        except RefreshError as error:
            raise PermissionError(f"Google access has expired (test access lasts 7 days). {CONNECT}") from error
        TOKEN_FILE.write_text(creds.to_json(), encoding="utf-8")
    return AuthorizedSession(creds)


def call(session, method, url, **kwargs):
    reply = session.request(method, url, timeout=20, **kwargs)
    if not reply.ok:
        try:
            reason = reply.json()["error"]["message"]
        except (ValueError, KeyError, TypeError):
            reason = "no reason given"
        raise ConnectionError(f"Google answered {reply.status_code}: {reason}")
    return reply.json()


def find_calendar(session):
    page = call(session, "GET", f"{CAL}/users/me/calendarList", params={"maxResults": 250})
    return next((c["id"] for c in page.get("items", []) if c.get("summary") == CALENDAR), None)


def find_label(session):
    labels = call(session, "GET", f"{GMAIL}/labels").get("labels", [])
    return next((x["id"] for x in labels if x["name"] == LABEL), None)


def events_url(calendar_id):
    return f"{CAL}/calendars/{quote(calendar_id, safe='')}/events"


def read_calendar(session=None):
    """Same shape as data/sources/calendar.json, plus "clicked" for guests who answered the invite."""
    session = session or read_session()
    calendar_id = find_calendar(session)
    if not calendar_id:
        raise LookupError(f"There is no calendar called '{CALENDAR}'.")
    events = call(session, "GET", events_url(calendar_id)).get("items", [])
    if len(events) != 1:  # the guest list is for one event, so never guess which
        raise LookupError(f"'{CALENDAR}' must hold exactly one event. It holds {len(events)}.")
    event = events[0]
    return [{"id": f"calendar:{event['id']}", "event_id": "E1", "title": event.get("summary", ""), "attendees": [
        {"email": a["email"], "name": a.get("displayName", ""),
         **({"clicked": CLICKS[a["responseStatus"]]} if a.get("responseStatus") in CLICKS else {})}
        for a in event.get("attendees", []) if not a.get("organizer") and not a.get("resource")]}]


def plain_text(part):
    """The first plain-text part of an email, or an empty string."""
    data = part.get("body", {}).get("data")
    if part.get("mimeType") == "text/plain" and data and not part.get("filename"):
        return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", "replace").strip()
    return next((t for t in map(plain_text, part.get("parts", [])) if t), "")


def arrived(message):
    """When Gmail received it. The sender cannot change this one, unlike the date written in the email."""
    ms = message.get("internalDate")
    return datetime.fromtimestamp(int(ms) / 1000, timezone.utc).isoformat(timespec="seconds") if ms else ""


def read_emails(session=None):
    """Same shape as data/sources/emails.json, plus "date". Reads only emails that carry the label."""
    session = session or read_session()
    label = find_label(session)
    if not label:
        raise LookupError(f"There is no Gmail label called '{LABEL}'.")
    page = call(session, "GET", f"{GMAIL}/messages", params={"labelIds": label, "maxResults": MAX_EMAILS})
    if page.get("nextPageToken"):
        raise ValueError(f"More than {MAX_EMAILS} emails carry the label. Refusing to read only some of them.")
    if not page.get("messages"):
        raise LookupError(f"No email carries the label '{LABEL}'.")
    found = []
    for item in page["messages"]:
        message = call(session, "GET", f"{GMAIL}/messages/{item['id']}", params={"format": "full"})
        headers = {h["name"].lower(): h["value"] for h in message["payload"].get("headers", [])}
        found.append({"id": f"email:{message['id']}", "from": parseaddr(headers.get("from", ""))[1],
                      "date": arrived(message), "subject": headers.get("subject", ""),
                      "body": plain_text(message["payload"]) or message.get("snippet", "")})
    return found


def setup(session):
    """Add the made-up event and emails. Safe to run twice."""
    sources = ROOT / "data/sources"
    event = json.loads((sources / "calendar.json").read_text(encoding="utf-8"))[0]
    emails = json.loads((sources / "emails.json").read_text(encoding="utf-8"))
    events = json.loads((ROOT / "data/events.json").read_text(encoding="utf-8"))
    row = next(r for r in events if r["event_id"] == event["event_id"])

    calendar_id = find_calendar(session)
    if not calendar_id:
        calendar_id = call(session, "POST", f"{CAL}/calendars", json={
            "summary": CALENDAR, "timeZone": "Africa/Johannesburg"})["id"]
    if call(session, "GET", events_url(calendar_id)).get("items"):
        print("Calendar: already set up")
    else:
        start = datetime.fromisoformat(f"{row['date']}T{row['start_time']}")
        call(session, "POST", events_url(calendar_id), params={"sendUpdates": "none"}, json={
            "summary": event["title"], "location": row["venue"],
            "start": {"dateTime": start.isoformat(), "timeZone": "Africa/Johannesburg"},
            "end": {"dateTime": (start + timedelta(hours=2)).isoformat(), "timeZone": "Africa/Johannesburg"},
            "attendees": [{"email": a["email"], **({"displayName": a["name"]} if a["name"] else {})}
                          for a in event["attendees"]]})
        print("Calendar: added 1 event, no invites sent")

    label = find_label(session) or call(session, "POST", f"{GMAIL}/labels", json={"name": LABEL})["id"]
    already = call(session, "GET", f"{GMAIL}/labels/{label}").get("messagesTotal", 0)
    if already == len(emails):
        print("Gmail: already set up")
        return
    if already:
        raise ValueError(f"The label '{LABEL}' holds {already} emails, not {len(emails)}. "
                         "Delete them in Gmail, then run setup again.")
    for email in emails:
        message = EmailMessage()
        message["From"], message["To"] = email["from"], "events@eventdesk.example"
        message["Subject"] = email["subject"]
        message.set_content(email["body"])
        raw = base64.urlsafe_b64encode(message.as_bytes()).decode()
        call(session, "POST", f"{GMAIL}/messages", json={"raw": raw, "labelIds": [label]})
    print(f"Gmail: added {len(emails)} emails under the label '{LABEL}', nothing sent")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("setup", "connect", "check"))
    action = parser.parse_args().action
    try:
        if action == "setup":
            setup(AuthorizedSession(sign_in(WRITE)))
            return
        if action == "connect":
            TOKEN_FILE.write_text(sign_in(READ).to_json(), encoding="utf-8")
            print("Connected, read-only.")
        failed = False
        for name, read in (("Calendar", read_calendar), ("Gmail", read_emails)):
            try:
                rows = read()
                count = len(rows[0]["attendees"]) if name == "Calendar" else len(rows)
                print(f"{name}: OK, {count} {'invited people' if name == 'Calendar' else 'emails'}")
            except Exception as error:
                failed = True
                print(f"{name}: FAILED: {error}")
        if failed:
            sys.exit(1)
    except Exception as error:
        sys.exit(f"FAILED: {type(error).__name__}: {error}")


if __name__ == "__main__":
    main()
