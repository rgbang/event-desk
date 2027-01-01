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
.venv/Scripts/python -m streamlit run app.py --server.address localhost
```

- `--offline` uses a scripted stand-in for the AI. It is a simulation and needs no key. The company lookup still uses the internet.
- For the real model, copy `.env.example` to `.env`, add your OpenRouter key and leave out `--offline`. An `OPENROUTER_API_KEY` environment variable also works.
- `EVENT_DESK_MODEL` changes the model.
- `--broken read_emails` makes one tool fail. Any of the four tool names works.
- `python -m pytest` runs the tests.

## One agent, online and on your computer

```
message -> only a guest's name?  -> show that guest at once (no AI)
        -> the AI chooses        -> build the guest list (Part 2), then questions use the new list
                                 -> show the guest list (the whole newest list as a table)
                                 -> answer from the files with sources (Part 1)
```

The same `app.py` runs in both places. The only difference is what it reads:

| Where | Calendar and emails |
|---|---|
| Public website | Made-up sample files. It has no Google access. |
| Your computer | The demo Google Calendar and Gmail, once connected (below) |

```
.venv/Scripts/python -m streamlit run app.py --server.address localhost
```

- `--server.address localhost` keeps the page on your computer. Without it, the page uses the sample files.
- A new list lasts for that visit only. It never changes `data/attendees.csv`; use the download button to keep it.
- "How the list was checked" shows what each rule found. Plain Python does the checks, not the AI.
- One visit allows 20 messages and 3 new lists, to protect the spending limit.
- To see a failure, add `/?broken=read_emails` to the address. `/?sample=1` uses the sample files. `/?offline=1` is a simulation with no AI.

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

To switch to another Google account:

1. If the Google Cloud project is in test mode, add the new account there as a test user.
2. Run `setup`, choose the new account in the browser and tick every box.
3. Run `connect` and do the same. This replaces the old `token.json`.

## How a guest's status is decided

| What the guest did | Status |
|---|---|
| Emailed from their own address | What the email says |
| Sent more than one email | The newest email that gives an answer counts, and the guest is flagged |
| Clicked "Yes" or "No" on the invite, with no email | Attending or declined |
| Clicked "Maybe", with no email | No reply, and flagged |
| Email and click disagree | The email is kept, and the guest is flagged |
| Nothing | No reply |

## Test the answers with the real AI

```
evaluation/questions.csv -> real AI -> plain Python marks each answer -> evaluation/results.csv
```

```
.venv/Scripts/python -m event_desk.evaluate
```

- It asks 30 questions twice and marks each answer PASS, FAIL or ERROR. It needs the OpenRouter key and uses a little credit.
- Add a line to `questions.csv` to test another question. The right answers match the sample files in `data/`, so change them if that data changes.
- It tests questions about the saved sample list. It does not use Google or build a new guest list.
- The marking looks for words, so read every FAIL by hand. `--broken` makes every AI call fail, to show that an error never counts as a pass.
- On 1 January 2027, 60 of 60 answers passed. This is a small test on made-up data.

## Current limits

- In the terminal, the calendar and emails come from local sample files unless you add `--google`.
- It is built for small events. The live AI built lists of 30 and 60 made-up guests with no mistakes on 31 December 2026, once each, with a simulated calendar and emails. More than 50 emails are refused.
- Clicks on a calendar invite were tested only with a fake Google. No real guest has clicked yet.
- The check for a mixed-up "yes" and "no" knows common phrases only, such as "can't make it". It flags the guest and never changes the answer.
- A follow-up question can still get "I don't know", for example "How many people are attending?" straight after a question about another event.
- The automated tests use a fake Google. The agent was also run 3 times on a real Google account on 30 December 2026: all 3 finished with the same 7 people, statuses and flags.
- The AI's wording can vary between runs. It may fill in a company for someone who has no email address; the list flags it as "company not verified".
- The company lookup checks `companies.csv`, then Wikidata (free, no key). Wikidata mostly holds well-known companies, so a small one can show "company not found".
