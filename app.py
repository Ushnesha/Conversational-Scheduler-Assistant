"""Streamlit chat UI.  Run with:  streamlit run app.py"""
from datetime import timedelta

import openai
import streamlit as st
from dotenv import load_dotenv

import timeutils as tu
from agent import Agent
from cal_com import CalClient, CalError

load_dotenv()
st.set_page_config(page_title="Cal Assistant", page_icon="📅", layout="centered")

EXAMPLES = [
    "What's on my calendar tomorrow?",
    "Book a 30-min intro with a candidate Thursday afternoon",
    "Show my meetings this week",
    "Move my 3pm to later today",
]

@st.cache_resource
def get_cal():
    return CalClient()


@st.cache_data(ttl=60, show_spinner=False)
def upcoming(tz):
    """Next few meetings for the sidebar."""
    items = []
    for b in get_cal().list_bookings(status="upcoming") or []:
        if b.get("status") == "cancelled":
            continue
        local = tu.to_local(b["start"], tz)
        who = ", ".join(a["name"] for a in b.get("attendees", [])) or b["title"]
        items.append((local, who, b.get("duration")))
    return sorted(items)[:6]

def start_session():
    if "agent" in st.session_state:
        return True
    try:
        me = get_cal().me()
    except KeyError:
        st.error("CAL_API_KEY is missing. Add it to your `.env` file and restart.")
        return False
    except CalError as e:
        st.error(f"Couldn't connect to cal.com: {e}")
        return False

    st.session_state.me = me
    st.session_state.agent = Agent(get_cal(), me["timeZone"], user_name=me.get("name"))
    st.session_state.chat = []
    return True

def handle(text):
    agent = st.session_state.agent
    st.session_state.chat.append(("user", text))
    try:
        with st.spinner("On it…"):
            reply = agent.send(text)
    except openai.APIConnectionError:
        reply = (
            f"I can't reach the language model at `{agent.llm.base_url}`. "
            "Is Ollama running (`ollama serve`)?"
        )
    except openai.APIError as e:
        reply = f"The language model returned an error: {e}"
    st.session_state.chat.append(("assistant", reply))


def answer_pending(confirmed):
    agent = st.session_state.agent
    with st.spinner("Updating your calendar…"):
        reply = agent.confirm() if confirmed else agent.decline()
    st.session_state.chat.append(("assistant", reply))
    upcoming.clear()

if not start_session():
    st.stop()

agent = st.session_state.agent
me = st.session_state.me
tz = me["timeZone"]

with st.sidebar:
    st.markdown(f"### 👋 {me.get('name') or 'Hi there'}")
    st.caption(f"🌍 {tz}  ·  🤖 {agent.model}")

    st.markdown("#### Coming up")
    try:
        meetings = upcoming(tz)
    except CalError as e:
        meetings = []
        st.caption(f"Couldn't load meetings: {e}")
    if not meetings:
        st.caption("Nothing booked. Enjoy the quiet 🌿")
    for local, who, minutes in meetings:
        today = tu.now_in(tz).date()
        day = "Today" if local.date() == today else "Tomorrow" if local.date() == today + timedelta(days=1) else f"{local:%a, %b} {local.day}"
        st.markdown(f"**{day} · {tu.clock(local)}**  \n{who}" + (f" · {minutes} min" if minutes else ""))

    st.divider()
    if st.button("🔄 Refresh", use_container_width=True):
        upcoming.clear()
        st.rerun()
    if st.button("🧹 New conversation", use_container_width=True):
        agent.reset()
        st.session_state.chat = []
        st.rerun()

st.title("📅 Cal Assistant")

if not st.session_state.chat:
    st.markdown("Tell me what you need in plain words. I'll check your calendar and ask before changing anything.")
    cols = st.columns(2)
    for i, example in enumerate(EXAMPLES):
        if cols[i % 2].button(example, key=f"ex{i}", use_container_width=True):
            handle(example)
            st.rerun()

for role, text in st.session_state.chat:
    with st.chat_message(role, avatar="🧑‍💼" if role == "user" else "📅"):
        st.markdown(text)

if agent.pending:
    left, right, _ = st.columns([1, 1, 2])
    if left.button("✅ Confirm", type="primary", use_container_width=True):
        answer_pending(True)
        st.rerun()
    if right.button("✖️ Never mind", use_container_width=True):
        answer_pending(False)
        st.rerun()

prompt = st.chat_input("e.g. move my 3pm to later today")
if prompt:
    handle(prompt)
    upcoming.clear()
    st.rerun()