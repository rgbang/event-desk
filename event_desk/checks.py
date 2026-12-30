"""Plain rules that clean the agent's list and compare it with the sources."""
import csv
import json
import re

FIELDS = ["event_id", "name", "email", "company", "status", "dietary", "sources", "flags"]
STATUSES = {"attending", "declined", "no reply"}


def tidy(value):
    return " ".join(str(value or "").split())


def safe_cell(value):
    """Stop a spreadsheet from running email text as a formula."""
    return "'" + value if value[:1] in ("=", "+", "-", "@") else value


def clean_and_verify(records, calendar, emails, lookups, warnings=()):
    """lookups maps a domain to a company name, None (not found) or an Exception."""
    texts = {item["id"]: json.dumps(item, ensure_ascii=False).lower() for item in calendar + emails}
    people = {}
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
        person = people.setdefault(email or name.lower(), {
            "event_id": "E1", "name": "", "email": email, "company": "", "status": status,
            "dietary": "", "sources": [], "flags": []})
        person["name"] = person["name"] or name
        person["company"] = person["company"] or tidy(record.get("company"))
        person["dietary"] = person["dietary"] or tidy(record.get("dietary"))
        person["sources"] += [s for s in sources if s not in person["sources"]]
        if status != person["status"]:
            if "no reply" in (status, person["status"]):
                person["status"] = status if person["status"] == "no reply" else person["status"]
            else:
                person["flags"].append("sources disagree about attendance")

    invited = {a["email"].strip().lower() for event in calendar for a in event["attendees"]}
    senders = {e["from"].strip().lower() for e in emails}
    missing = sorted((invited | senders) - set(people))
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
        # Only a person's own email can confirm or decline. This is a rule, not the AI's opinion.
        if p["email"] in senders:
            if p["status"] == "no reply":
                flags.append("they replied, but the reply was not used")
        else:
            if p["email"] not in invited:
                flags.append("named by someone else, not confirmed")
            elif p["status"] != "no reply":
                flags.append(f"'{p['status']}' removed: no reply from this person")
            p["status"] = "no reply"
        flags += warnings
    return list(people.values())


def save(people, path):
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, FIELDS)
        writer.writeheader()
        for p in people:
            row = {**p, "sources": "; ".join(p["sources"]), "flags": "; ".join(p["flags"]) or "OK"}
            writer.writerow({k: safe_cell(v) for k, v in row.items()})
