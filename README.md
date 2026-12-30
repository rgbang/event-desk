# Event Desk

Event Desk builds one checked guest list, then answers questions from it and shows its sources.

```
calendar + emails + company lookup (own file, then Wikidata) -> agent -> Python checks -> attendees.csv
attendees.csv + 3 event files -> search -> AI answer -> source check -> website
```

All people, events and emails in `data/` are made up. One made-up guest uses the real domain `microsoft.com`, to show the web lookup working. Never email that address.

## Run it

```
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt pytest
.venv/Scripts/python -m event_desk.agent --offline
.venv/Scripts/python -m streamlit run app.py
```

- `--offline` uses a scripted stand-in for the AI. It is a simulation and needs no key. The company lookup still uses the internet.
- For the real model, copy `.env.example` to `.env`, add your OpenRouter key and leave out `--offline`. An `OPENROUTER_API_KEY` environment variable also works.
- `EVENT_DESK_MODEL` changes the model.
- `--broken read_emails` makes one tool fail. Any of the four tool names works.
- `python -m pytest` runs the tests.

## Use a real Google Calendar and Gmail

Put a Google "Desktop app" client file next to `app.py` as `credentials.json`, then:

```
.venv/Scripts/python -m event_desk.google_data setup
.venv/Scripts/python -m event_desk.google_data connect
.venv/Scripts/python -m event_desk.agent --google
```

- `setup` adds the made-up event and five made-up emails to your account. It sends no emails or invites, and its access is not saved.
- `connect` saves read-only access in `token.json`. In Google's test mode it lasts 7 days.
- Google's permission covers the whole mailbox. The code reads only the label `event-desk-demo` and the calendar `Event Desk Demo`.

## Current limits

- The calendar and emails come from local sample files unless you add `--google`.
- The automated tests use a fake Google. The agent was also run 3 times on a real Google account on 30 December 2026: all 3 finished with the same 7 people, statuses and flags.
- The AI's wording can vary between runs. It may fill in a company for someone who has no email address; the list flags it as "company not verified".
- The company lookup checks `companies.csv`, then Wikidata (free, no key). Wikidata mostly holds well-known companies, so a small one can show "company not found".
