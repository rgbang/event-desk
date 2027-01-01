"""Event Desk: one chat agent that builds the guest list and answers questions about it.

python -m streamlit run app.py --server.address localhost     your computer: real Google, once connected
The public site runs the same file and always uses the made-up sample calendar and emails.
For testing only, the address can end in ?broken=read_emails (any tool), ?sample=1 (act like the public
site) or ?offline=1 (no AI, simulation).
"""
import streamlit as st

from event_desk import chat
from event_desk.agent import MAX_TURNS, TOOLS
from event_desk.llm import MissingKey, make_client
from event_desk.rag import Index, answer

MAX_QUESTIONS = 20  # both limits protect the spending limit on a public page
MAX_BUILDS = 3
STATUS_COLOURS = {"attending": "#A7E3C4", "declined": "#F5B5B5", "no reply": "#F8DC9A"}
FOUND_IN = {"calendar": "Calendar", "email": "Emails", "web": "Web"}

st.set_page_config(page_title="Event Desk", layout="wide")
offline = "offline" in st.query_params
broken = st.query_params.get("broken")
google = not offline and "sample" not in st.query_params and chat.uses_google(st.get_option("server.address"))

st.title("Event Desk")
st.caption("One agent: it builds the guest list and answers questions about it. All guests and events are made up. "
           + ("This copy reads the demo Google Calendar and Gmail." if google
              else "This copy reads a sample calendar and sample emails."))
if broken and broken not in TOOLS:
    st.error(f"There is no tool called {broken}. Use one of: {', '.join(TOOLS)}.")
    st.stop()
if offline or broken:
    st.warning("Test mode. " + ("No AI (simulation). " if offline else "")
               + (f"Broken on purpose: {chat.LABELS[broken]}." if broken else ""))


@st.cache_resource(show_spinner="Reading the event files...")
def saved_index():
    return Index()


def cite(index, ids):
    """Keep the row's text with the answer: a newer list can put someone else in that row."""
    return [(i, index.rows[i]) for i in ids]


def show_sources(sources):
    if sources:
        with st.expander("Where this came from"):
            for i, text in sources:
                file, row = i.split(":", 1)
                st.markdown(f"**{file}, {row if row == 'all rows' else 'row ' + row}**")
                st.text(text)


def show_guests(guests, csv, key):
    """The whole list: numbers first, then everyone, then who needs a person to look and why."""
    look = [g for g in guests if g["flags"] != "OK"]
    st.subheader(f"Guest list: {len(guests)} people")
    with st.container(horizontal=True):
        for label, count in [*((s.capitalize(), sum(g["status"] == s for g in guests)) for s in STATUS_COLOURS),
                             ("To check", len(look))]:
            st.metric(label, count, border=True, width=130)
    st.dataframe(
        [{"Name": g["name"] or "Missing", "Status": [g["status"].capitalize()], "Company": g["company"] or "Not known",
          "Dietary": g["dietary"].capitalize() or "Not stated", "Check": "OK" if g["flags"] == "OK" else "⚠ See below",
          "Email": g["email"] or "Missing",
          "Found in": ", ".join(v for k, v in FOUND_IN.items() if f"{k}:" in g["sources"])} for g in guests],
        hide_index=True, height="content" if len(guests) <= 15 else 560,
        column_config={"Name": st.column_config.TextColumn(pinned=True), "Status": st.column_config.MultiselectColumn(
            options=[s.capitalize() for s in STATUS_COLOURS], color=list(STATUS_COLOURS.values()))})
    if look:
        with st.container(border=True):
            st.markdown("**A person should check these guests**")
            for g in look:
                st.markdown(f"⚠ **{g['name'] or g['email']}**: {g['flags']}")
    st.download_button("Download the list", csv, "attendees.csv", "text/csv", key=key, icon=":material/download:")


def show_build(built):
    """How the agent made and checked the list."""
    if built["people"]:
        with st.expander("How the list was checked", expanded=True):
            st.caption("Plain rules did these checks, not the AI.")
            st.table(built["checks"])
    else:
        st.error("No new list was saved. Questions still use the list from before.")
    if built["summary"].startswith("STOPPED"):
        st.error(built["summary"])
    with st.expander("What the agent did"):
        for line in built["steps"]:
            st.markdown(line)


def newest_index():
    return st.session_state.get("index") or saved_index()


def whole_list():
    """Kept with the turn, so an older turn still shows its own list after a new build."""
    index = newest_index()
    return {"guests": list(index.guests.values()), "csv": index.csv}


def build_list(client):
    if sum("built" in t for t in turns) >= MAX_BUILDS:
        return {"answer": f"This demo builds at most {MAX_BUILDS} lists per visit. You can still ask questions."}
    steps = []
    with st.status(f"Building the guest list (at most {MAX_TURNS} turns)...", expanded=True) as status:
        def show(line):
            steps.append(line)
            st.markdown(line)

        try:
            built = chat.build(client, show, broken, google)
        except Exception as error:
            print(f"BUILD ERROR {type(error).__name__}: {error}")
            built = {"summary": f"STOPPED: {type(error).__name__}. Please try again.", "people": None}
        status.update(label="Finished", state="complete" if built["people"] else "error")
    if built["people"]:
        st.session_state["index"] = built.pop("index")
    return {"answer": built["summary"], "built": {**built, "steps": steps}, **(whole_list() if built["people"] else {})}


def reply(message):
    """Work out one turn. Returns what to show and keep."""
    index = newest_index()
    if guests := chat.find_guests(index, message)[:10]:
        return {"answer": "\n\n".join(chat.describe(g) for _, g in guests), "sources": cite(index, [i for i, _ in guests])}
    history = [(t["question"], t["answer"]) for t in turns if "error" not in t]
    client = None if offline else make_client()
    if offline:
        action, question = next((a for word, a in (("build", "build"), ("list", "show")) if word in message.lower()), None), None
    else:
        action, question = chat.choose(client, message, history)
    if action == "build":
        turn = build_list(client)
    elif action == "show":
        which = "the newest list, built in this visit" if "index" in st.session_state else "the saved list"
        turn = {"answer": f"This is {which}. To read the calendar and emails again, say: build the guest list.", **whole_list()}
    else:
        turn = {}
    if action and (not question or "guests" not in turn):
        return turn
    if offline:
        raise MissingKey("offline")
    index = newest_index()
    text, ids = answer(index, client, question, history)
    return {**turn, "answer": text, "sources": cite(index, ids)}


saved_index()
turns = st.session_state.setdefault("turns", [])
for number, turn in enumerate(turns):
    st.chat_message("user").write(turn["question"])
    with st.chat_message("assistant"):
        if "guests" in turn:
            show_guests(turn["guests"], turn["csv"], f"csv{number}")
        if "built" in turn:
            show_build(turn["built"])
        if "error" in turn:
            (st.warning if turn["error"] == "key" else st.error)(turn["answer"])
        elif not turn["answer"].startswith("STOPPED"):  # show_build already showed that one
            st.write(turn["answer"])
        show_sources(turn.get("sources"))

if not turns:
    with st.container(border=True):
        st.markdown("**What you can type**\n\n"
                    "| To do this | Type something like |\n|---|---|\n"
                    "| See everyone | Show me the guest list |\n"
                    "| Find one person | Thandi |\n"
                    "| Ask anything | How many people are attending? |\n"
                    "| Make a fresh list | Build the guest list |")

if len(turns) >= MAX_QUESTIONS:
    st.info(f"This demo allows {MAX_QUESTIONS} messages per visit. Reload the page to start again.")
elif message := st.chat_input("Type a name, ask a question, or say: show me the guest list", max_chars=300):
    st.chat_message("user").write(message)
    with st.chat_message("assistant"), st.spinner("Working..."):
        try:
            turn = reply(message)
        except MissingKey:
            index = newest_index()
            turn = {"error": "key", "answer": "The AI model is not connected yet. These are the closest rows, not an answer.",
                    "sources": cite(index, [i for i, _ in index.search(message)[:5]])}
        except Exception as error:
            print(f"ANSWER ERROR {type(error).__name__}: {error}")
            turn = {"error": "failed", "answer": f"No answer: {type(error).__name__}. Please try again."}
    turns.append({"question": message, **turn})
    st.rerun()
