"""Plain rules that clean the agent's list and compare it with the sources."""
import csv
import json
import re

FIELDS = ["event_id", "name", "email", "company", "status", "dietary", "sources", "flags"]
STATUSES = {"attending", "declined", "no reply"}
CLICKED = {"yes": "attending", "no": "declined"}  # "maybe" is not an answer, so it stays "no reply"

# A safety net for a misread email. It only knows these phrases; it does not understand the email.
COMING = r"(make|come|attend|join|be (there|able|coming|attending|joining))\b"
SAYS_NO = re.compile(rf"\b(can'?t|cannot|can not|won'?t|will not|unable to|not able to) (\w+ )?{COMING}"
                     r"|\bnot (coming|attending|joining)\b|\b(must|have to) decline\b|\bsorry,? (but )?(no|not)\b")
SAYS_YES = re.compile(rf"\b(i'll|i will|we'll|we will|happy to|glad to) (\w+ )?{COMING}"
                      r"|\b(yes|count me in|see you there)\b")


def own_words(body):
    """The email without the older message quoted under it."""
    body = re.split(r"\nOn .{0,200}?wrote:", body.replace("\u2019", "'"), maxsplit=1, flags=re.S)[0]
    return tidy(" ".join(line for line in body.splitlines() if not line.startswith(">"))).lower()


def misread(status, text):
    """Warn when the AI's status and the plain words of the email point opposite ways."""
    if status == "attending" and SAYS_NO.search(text):
        return ["their email may say no, please read it"]
    if status == "declined" and SAYS_YES.search(text) and not SAYS_NO.search(text):
        return ["their email may say yes, please read it"]
    return []


def own_emails(emails):
    """Each person's own emails, newest first, and who has more than one with a date missing."""
    own = {}
    for e in emails:
        own.setdefault(e["from"].strip().lower(), []).append(e)
    undated = {who for who, sent in own.items() if len(sent) > 1 and not all(e.get("date") for e in sent)}
    return {who: sorted(sent, key=lambda e: e.get("date") or "", reverse=True) for who, sent in own.items()}, undated


def newest_answer(sent):
    """The words of the newest email with a clear yes or no. A later "where do I park?" does not undo a yes."""
    said = [own_words(e["body"]) for e in sent]
    return next((t for t in said if SAYS_NO.search(t) or SAYS_YES.search(t)), "")


def tidy(value):
    return " ".join(str(value or "").split())


def safe_cell(value):
    """Stop a spreadsheet from running email text as a formula."""
    return "'" + value if value[:1] in ("=", "+", "-", "@") else value


def clean_and_verify(records, calendar, emails, lookups, warnings=()):
    """lookups maps a domain to a company name, None (not found) or an Exception."""
    texts = {item["id"]: json.dumps(item, ensure_ascii=False).lower() for item in calendar + emails}
    own, undated = own_emails(emails)
    people, newest_used = {}, {}
    for record in records:
        name = tidy(record.get("name")).title()
        email = tidy(record.get("email")).lower()
        status = tidy(record.get("status")).lower()
        if not name and not email:
            raise ValueError("A record has no name and no email. Give at least one.")
        if status not in STATUSES:
            raise ValueError(f"Status '{status}' is not allowed. Use one of {sorted(STATUSES)}.")
        sources = [s for s in record.get("sources") or [] if s in texts]
        if not sources:
            raise ValueError(f"{name or email} has no real source id. Use the ids the tools returned.")
        key = email or name.lower()
        # The date of the newest email of their own behind this record. Blank when dates cannot decide.
        when = "" if email in undated else max((e.get("date") or "" for e in own.get(email, []) if e["id"] in sources), default="")
        newer, dated = when > newest_used.get(key, ""), bool(when and newest_used.get(key))
        person = people.setdefault(key, {
            "event_id": "E1", "name": "", "email": email, "company": "", "status": status,
            "dietary": "", "sources": [], "flags": []})
        person["name"] = person["name"] or name
        person["company"] = person["company"] or tidy(record.get("company"))
        diet = tidy(record.get("dietary"))
        person["dietary"] = diet if diet and (newer or not person["dietary"]) else person["dietary"]
        person["sources"] += [s for s in sources if s not in person["sources"]]
        if status != person["status"]:
            if "no reply" in (status, person["status"]):
                person["status"] = status if person["status"] == "no reply" else person["status"]
            elif dated and when != newest_used[key]:  # two emails from this person: the newest wins
                person["status"] = status if newer else person["status"]
            else:
                person["flags"].append("sources disagree about attendance")
        if status != "no reply":
            newest_used[key] = max(when, newest_used.get(key, ""))

    invited = {a["email"].strip().lower(): a.get("clicked") for event in calendar for a in event["attendees"]}
    senders = set(own)
    missing = sorted((set(invited) | senders) - set(people))
    if missing:
        raise ValueError(f"These people were invited or replied, but are missing from the list: {', '.join(missing)}")

    names = [p["name"] for p in people.values() if p["name"]]
    for p in people.values():
        cited = " ".join(texts[s] for s in p["sources"])
        words = set(re.findall(r"\w+", cited))
        flags = p["flags"]
        if not p["name"]:
            flags.append("missing name")
        elif not set(re.findall(r"\w+", p["name"].lower())) <= words:
            flags.append("name not found in its source")
        if names.count(p["name"]) > 1:
            flags.append("possible duplicate")
        if p["dietary"] and not set(re.findall(r"\w+", p["dietary"].lower())) <= words:
            flags.append("dietary need not found in its source")
        if not p["email"]:
            flags.append("missing email")
            flags.append("company not verified")
        else:
            if p["email"] not in cited:
                flags.append("email not found in its source")
            domain = p["email"].split("@")[-1]
            official = lookups.get(domain, LookupError("not looked up"))
            if isinstance(official, Exception):
                flags.append(f"company not verified: {official}")
            elif official is None:
                flags.append("company not found")
            else:
                if p["company"] and p["company"] != official:
                    flags.append(f"company corrected from '{p['company']}'")
                p["company"] = official
        # Only a person's own email or own click can confirm or decline. This is a rule, not the AI's opinion.
        click = invited.get(p["email"])
        clicked = CLICKED.get(click)
        if p["email"] in senders:
            if p["status"] == "no reply":
                flags.append("they replied, but the reply was not used")
                p["status"] = clicked or "no reply"
            elif clicked and clicked != p["status"]:
                flags.append(f"they clicked {click.title()} on the invite, but the email was read as {p['status']}")
            sent = own[p["email"]]
            if p["email"] in undated:
                flags.append(f"they sent {len(sent)} emails and a date is missing, please read them")
                flags += misread(p["status"], " ".join(own_words(e["body"]) for e in sent))
            else:
                if len(sent) > 1:
                    flags.append(f"they sent {len(sent)} emails, the newest answer counts")
                flags += misread(p["status"], newest_answer(sent))
        elif clicked:
            if p["status"] not in (clicked, "no reply"):
                flags.append(f"'{p['status']}' corrected: they clicked {click.title()} on the invite")
            p["status"] = clicked
        else:
            if click == "maybe":
                flags.append("they clicked Maybe on the invite")
            if p["email"] not in invited:
                flags.append("named by someone else, not confirmed")
            elif p["status"] != "no reply":
                flags.append(f"'{p['status']}' removed: no reply from this person")
            p["status"] = "no reply"
        flags += warnings
    return list(people.values())


# Which check raised each flag: (check, words in the flag, result when nothing was flagged)
EMAIL_RULE = "Only a person's own email or own click on the invite confirms or declines"
MISREAD_RULE = "The AI did not mix up a yes and a no"
CHECKS = [
    ("Every source was read", ("not read",), "Calendar and emails were read"),
    ("Every detail is really in its source", ("not found in its source",), "Names, emails and dietary needs all found"),
    ("Company matches the official name", ("company",), "All confirmed"),
    (EMAIL_RULE,
     ("not confirmed", "removed: no reply", "reply was not used", "disagree", "they clicked", "they sent"), "All statuses backed by their own answer"),
    (MISREAD_RULE, ("their email may say",), "No email seems to say the opposite"),
    ("Nothing important is missing", ("missing",), "Every guest has a name and an email"),
]


def explain(people, sent, refused=()):
    """Say in plain words what each rule checked and what it found. Built from the flags, not by the AI."""
    twins = [p["name"] for p in people if "possible duplicate" in p["flags"]]
    rows = [
        {"Check": "Nobody is left out, and every guest has a real source",
         "Result": "".join(f"Refused the AI's list: {r} " for r in refused) + ("Then passed" if refused else "Passed")},
        {"Check": "One row per person",
         "Result": f"The AI sent {sent} rows, the list has {len(people)} people"
                   + (f". Possible duplicate: {', '.join(twins)}" if twins else "")}]
    for check, words, fine in CHECKS:
        found = [f"{p['name'] or p['email']}: {flag}" for p in people for flag in p["flags"]
                 if any(w in flag for w in words)]
        if check in (EMAIL_RULE, MISREAD_RULE) and not found and any("emails not read" in p["flags"] for p in people):
            fine = "Could not check: the emails were not read"
        rows.append({"Check": check, "Result": "; ".join(found) or fine})
    return rows


def save(people, path):
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, FIELDS)
        writer.writeheader()
        for p in people:
            row = {**p, "sources": "; ".join(p["sources"]), "flags": "; ".join(p["flags"]) or "OK"}
            writer.writerow({k: safe_cell(v) for k, v in row.items()})
