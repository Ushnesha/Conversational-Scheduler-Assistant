# 📅 Cal Assistant: a conversational scheduler for cal.com

A chat assistant for a busy founder who manages their calendar on cal.com. Instead of using forms or menus, you type what you need:

> *"What's on my calendar tomorrow?"*
> *"Book a 30-min intro with a candidate Thursday afternoon"*
> *"Move my 3pm to later today"*
> *"Cancel my meeting with Alex on Friday"*

The assistant checks your calendar, finds free times, asks only for the details it's missing, and **asks you to confirm before it changes anything**.

![Demo: list meetings, book, reschedule and cancel through chat](docs/demo.gif)

*Demo, running locally with `qwen2.5:14b`: list this week's meetings, book an intro, move it, then cancel it. Each change waits for **Confirm**.*

## What it can do

| | |
|---|---|
| **Book** | Picks the event type that matches the length you asked for, finds free times on the day you mean, asks for the guest's name and email, then books the meeting. |
| **See** | Lists your meetings for any day or range, like "tomorrow" or "this week". The sidebar also shows what's coming up next. |
| **Cancel** | Finds the meeting you mean (e.g. "my 3pm") and cancels it. |
| **Reschedule** | Moves a meeting to a new time after checking that the new time is free. |

The app has a **Streamlit web UI** (`app.py`) and a **terminal version** (`cli.py`), which share the same agent.

## Setup

**Requirements:** Python 3.11+ and a cal.com account.

```bash
git clone https://github.com/Ushnesha/Conversational-Scheduler-Assistant.git
cd Conversational-Scheduler-Assistant
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env               # then fill in the values
```

### 1. cal.com API key
1. Sign up at [cal.com](https://cal.com).
2. Create at least one **event type**, e.g. "30 min meeting". You need one to book meetings.
3. Go to **Settings → Developer → API Keys**, create a key and put it in `.env` as `CAL_API_KEY`.

### 2. A language model
The assistant works with any **OpenAI-compatible** endpoint that supports tool calling. Set it up in `.env`:

| Variable | Description | Default |
|---|---|---|
| `LLM_BASE_URL` | Chat completions endpoint | `http://localhost:11434/v1` (Ollama) |
| `LLM_API_KEY` | API key | `ollama` |
| `LLM_MODEL` | Model name | `qwen2.5:7b` |

**Local, free option (Ollama):**
```bash
ollama pull qwen2.5:14b     # recommended; qwen2.5:7b works but is less reliable at multi-step requests
ollama serve
```
Then set `LLM_MODEL=qwen2.5:14b` in `.env`.

**Hosted option (e.g. OpenAI):** set `LLM_BASE_URL=https://api.openai.com/v1`, your key, and a model such as `gpt-4o-mini`. Larger models are noticeably more reliable at multi-step tool use.

## Run

```bash
streamlit run app.py     # web UI at http://localhost:8501
python cli.py            # terminal chat (reply "yes"/"no" to confirm)
```

## How it works

```
 user ──► app.py / cli.py ──► agent.py ──► LLM (tool calling)
                                 │
                                 ▼
                              tools.py ──► cal_com.py ──► cal.com API v2
                                 │
                          timeutils.py (time zones, dates)
```

- **`agent.py`**: the conversation loop. It sends the history and tool schemas to the LLM, runs the tools it calls, feeds the results back, and repeats until the model answers in text (up to 6 steps).
- **`tools.py`**: six tools the model can call: `get_event_types`, `find_slots`, `list_bookings`, `create_booking`, `cancel_booking` and `reschedule_booking`.
- **`cal_com.py`**: a small wrapper around the cal.com v2 API (`/me`, `/event-types`, `/slots`, `/bookings`), with the right `cal-api-version` header for each endpoint.
- **`timeutils.py`**: converts between the user's local time zone and UTC, and handles phrases like "morning", "afternoon" and "evening".

### Design decisions

- **Nothing changes without your OK.** The write tools (create, cancel, reschedule) don't call cal.com directly. Instead they check the request and return a *pending action* with a plain-English summary ("Move **meeting with Sam from Tue, Dec 15 · 2:00 PM to Tue, Dec 15 · 4:00 PM**?"). The change only happens when you click **Confirm** (or reply "yes" in the terminal).
- **The model can't invent times or meetings.** Before a booking or reschedule becomes a pending action, the time is checked against cal.com's `/slots`. If the time isn't free, the model gets back the closest free times to offer instead. A meeting ID only works if it came from a recent `list_bookings` call.
- **No acting on old information.** After any change, the model can't cancel or move another meeting until it has seen the current bookings. If it tries, it gets the fresh list back and has to choose again. This stops it acting on a meeting it remembers from earlier in the chat.
- **No false "done".** If the model says something was booked, moved or cancelled when no change is waiting for confirmation, that reply is held back. The model is told to call the tool instead.
- **Errors go back to the model.** Wrong arguments, unknown event types or a rejected time are returned to the LLM as plain-language errors, so it can fix the problem or ask you, instead of crashing.
- **Relative dates are handled reliably.** The system prompt includes the current time in your cal.com time zone and a list of the next 14 dates with their weekdays. This means "Thursday" and "tomorrow" resolve correctly even with small models. All times shown and accepted are in your local time zone.
- **Works with any model.** It uses the OpenAI-compatible API, removes `<think>` blocks from reasoning models, and also reads tool calls that some local servers return as `<tool_call>` text.

## Project structure

```
app.py          Streamlit web UI
cli.py          Terminal chat
agent.py        LLM ↔ tools loop, confirmation handling
tools.py        Tool schemas + implementations
cal_com.py      cal.com API v2 client
timeutils.py    Time zone and date helpers
```
