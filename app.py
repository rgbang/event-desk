import streamlit as st

from event_desk.llm import MissingKey, make_client
from event_desk.rag import Index, answer

MAX_QUESTIONS = 20  # protects the spending limit on a public page

st.set_page_config(page_title="Event Desk")
st.title("Event Desk")
st.caption("Ask about guests, events, policies and companies. All guests and events are made up.")


@st.cache_resource(show_spinner="Reading the event files...")
def get_index():
    return Index()


def show_sources(ids):
    if ids:
        with st.expander("Where this came from"):
            for i in ids:
                file, row = i.split(":", 1)
                st.markdown(f"**{file}, {row if row == 'all rows' else 'row ' + row}**")
                st.text(index.rows.get(i, "This row has changed since the answer."))


index = get_index()
turns = st.session_state.setdefault("turns", [])
for q, a, ids in turns:
    st.chat_message("user").write(q)
    with st.chat_message("assistant"):
        st.write(a)
        show_sources(ids)

if not turns:
    st.write("Try: Who from Acme is coming? Can someone bring a guest? How many people are attending?")

if len(turns) >= MAX_QUESTIONS:
    st.info("This demo allows 20 questions per visit. Reload the page to start again.")
elif question := st.chat_input("Ask a question", max_chars=300):
    st.chat_message("user").write(question)
    with st.chat_message("assistant"):
        try:
            text, ids = answer(index, make_client(), question, [(q, a) for q, a, _ in turns])
            st.write(text)
            show_sources(ids)
            turns.append((question, text, ids))
        except MissingKey:
            st.warning("The AI model is not connected yet. These are the closest rows, not an answer.")
            show_sources([i for i, _ in index.search(question)[:5]])
        except Exception as error:
            print(f"ANSWER ERROR {type(error).__name__}: {error}")
            st.error(f"No answer: {type(error).__name__}. Please try again.")
