"""The one chat agent. It decides what each message needs, then uses Part 2 (build) or Part 1 (answer).

message -> a guest's name?  -> show that guest (plain Python, no AI)
        -> the AI chooses   -> build_guest_list       (agent.py + checks.py)
                            -> show_guest_list        (the whole newest list, no AI writing)
                            -> answer_from_files      (rag.py), using the newest list
"""
import json
import re
import shutil
import tempfile
from pathlib import Path
from types import SimpleNamespace as NS

from .agent import Desk, ScriptedModel, run, schema
from .checks import explain
from .google_data import TOKEN_FILE
from .llm import ask
from .rag import DATA, FILES, Index

CHOOSE = """You are Event Desk, an assistant for one event. Choose the tool for the last message.
build_guest_list: only when the user asks to build, make, refresh, update or re-check the guest list.
show_guest_list: when the user wants to see the guest list, the whole list, or everyone on it.
answer_from_files: every other message, including questions about some guests, one guest, or a number.
If the user asks to build or see the list and also asks something, put the something in that tool's question. Always call a tool. Never answer by yourself."""
ALSO = {"question": {"type": "string", "description": "What else the user asked, to answer from the list. "
                     "Example: who is vegetarian? Empty when they only asked for the list."}}
SCHEMAS = [
    schema("build_guest_list", "Read the calendar and emails, look up companies, check and save a new guest list.", ALSO),
    schema("show_guest_list", "Show every guest on the newest list as a table. Builds nothing.", ALSO),
    schema("answer_from_files", "Answer from the guest list, events, policies and companies.",
           {"question": {"type": "string", "description": "The question to answer, complete on its own."}}),
]
ACTIONS = {"build_guest_list": "build", "show_guest_list": "show"}
LABELS = {"read_calendar": "Read the calendar", "read_emails": "Read the emails",
          "lookup_company": "Look up a company", "save_attendees": "Check and save the list"}


def uses_google(address):
    """Real Google only when the page is limited to this computer and Google is connected.

    The public site has no token.json and no localhost limit, so it always uses the sample files.
    """
    return address in ("localhost", "127.0.0.1") and TOKEN_FILE.exists()


def choose(client, message, history=()):
    """Returns ("build", "show" or None, question to answer or None)."""
    talk = [m for q, a in history[-3:] for m in ({"role": "user", "content": q}, {"role": "assistant", "content": a})]
    choice = ask(client, "choose", temperature=0, tools=SCHEMAS, messages=[
        {"role": "system", "content": CHOOSE}, *talk, {"role": "user", "content": message}])
    calls = {c.function.name: c.function.arguments for c in choice.message.tool_calls or []}
    action = next((ACTIONS[name] for name in ACTIONS if name in calls), None)
    if not action:
        return None, message  # also when no tool was chosen: the answer step only uses the files
    questions = []
    for arguments in calls.values():
        try:
            questions.append(json.loads(arguments or "{}").get("question"))
        except (ValueError, AttributeError):
            pass
    asked = next((q for q in questions if q), None)
    return action, asked or (message if "answer_from_files" in calls else None)


def find_guests(index, message):
    """Typing only a name, part of a name or an email finds that guest at once."""
    text = message.strip().lower()
    words = set(re.findall(r"\w+", text))
    return [(i, g) for i, g in index.guests.items() if text and (
        text == g["email"].lower() or (words and words <= set(re.findall(r"\w+", g["name"].lower()))))]


def describe(guest):
    return (f"{guest['name'] or guest['email']}: {guest['status']}. "
            f"Company: {guest['company'] or 'not known'}. Dietary: {guest['dietary'] or 'not stated'}. "
            f"Email: {guest['email'] or 'missing'}. Check: {guest['flags']}.")


class LiveClient:
    """Passes calls to the model and shows why it stopped and the tokens used."""

    def __init__(self, client, show):
        self.client, self.show, self.count = client, show, 0
        self.chat = NS(completions=self)

    def create(self, **kwargs):
        self.count += 1
        reply = self.client.chat.completions.create(**kwargs)
        if reply.choices:
            usage = reply.usage
            self.show(f"**AI reply {self.count}** · stop_reason: `{reply.choices[0].finish_reason}` · "
                      f"tokens in {getattr(usage, 'prompt_tokens', '?')}, out {getattr(usage, 'completion_tokens', '?')}")
        return reply


class LiveDesk(Desk):
    """The same tools. Each step is shown, and what the checks received is kept."""

    def __init__(self, show, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.show, self.sent, self.refused = show, 0, []

    def save_attendees(self, attendees):
        try:
            result = super().save_attendees(attendees)
        except ValueError as error:  # the checks said no; the agent is told and may fix it
            self.refused.append(str(error))
            raise
        self.sent = len(attendees)
        return result

    def call(self, name, arguments):
        result = super().call(name, arguments)
        label = LABELS.get(name, name)
        if result["is_error"]:
            self.show(f":red[✗ {label}: {result['what_broke']}]")
        else:
            found = result["result"]
            detail = f": {found['domain']} → {found['company'] or 'not found'}" if name == "lookup_company" else ""
            self.show(f"✓ {label}{detail}")
        return result


def totals(people):
    """The closing sentence. Counted here, because the AI's own summary once miscounted a long list."""
    count = {s: sum(p["status"] == s for p in people) for s in ("attending", "declined", "no reply")}
    check = sum(bool(p["flags"]) for p in people)
    return (f"The new guest list has {len(people)} people: {count['attending']} attending, {count['declined']} declined, "
            f"{count['no reply']} with no reply. " + (f"{check} to check by hand." if check else "Nobody needs a check."))


def build(client, show, broken=None, google=False):
    """Build a list in a temporary folder, so data/attendees.csv and other visitors are never affected."""
    with tempfile.TemporaryDirectory() as name:
        folder = Path(name)
        out = folder / "attendees.csv"
        desk = LiveDesk(show, out, broken, google)
        summary = run(LiveClient(client or ScriptedModel(), show), desk)
        if not desk.people:
            return {"summary": summary, "people": None}
        for file in FILES:
            if file != out.name:
                shutil.copy(DATA / file, folder)
        return {"summary": totals(desk.people), "people": desk.people, "index": Index(folder),
                "checks": explain(desk.people, desk.sent, desk.refused)}
