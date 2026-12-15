"""The conversation loop: LLM <-> tools, with confirmation before any change."""
import json
import os
import re
import uuid

from openai import OpenAI

import timeutils as tu
from tools import TOOL_SCHEMAS, WRITE_TOOLS, Toolbox

MAX_STEPS = 6
MAX_HISTORY = 40

YES = {"yes", "y", "yep", "yeah", "sure", "ok", "okay", "confirm", "do it", "go ahead", "yes please"}
# "has been moved", "I've cancelled", "is now booked"... said without any change waiting for confirmation
CLAIMS_CHANGE = re.compile(
    r"\b(has been|have been|was|is now|i've|i have)\s+(successfully\s+)?"
    r"(booked|moved|rescheduled|cancell?ed|scheduled)\b",
    re.I,
)
# the model copying the confirmation prompt ("Cancel **meeting ...**?") instead of calling the tool
FAKE_CONFIRM = re.compile(
    r"^(book|cancel|move)\s+\*\*.+\*\*\?\s*$|^\s*confirm:|\bconfirm the (booking|reschedul\w*|cancell?ation)\b",
    re.I | re.M,
)

NO = {"no", "n", "nope", "cancel", "never mind", "nevermind", "stop", "don't", "dont"}

PROMPT = """You are a scheduling assistant for {name}, a busy founder who runs their day out of cal.com.
Today is {today} ({tz}). Every time you see or say is in {tz}.
Each user message ends with the current time in [brackets]; use it for "later today", "this afternoon" etc.

Dates for the next two weeks:
{dates}

How to work:
- Use the tools for anything about the calendar. Never make up meetings, free times or uids.
- Turn weekday names, "tomorrow", "later today" etc. into dates using the list above. Never ask the user for a date format.
- Morning is before 12:00, afternoon is 12:00-17:00, evening is after 17:00.
- Times you give to tools are local, format YYYY-MM-DDTHH:MM.

Booking a meeting:
1. Call get_event_types and pick the one whose length matches. If the user gave no length and there is a 30 minute type, use it.
2. Call find_slots for the day. If the user named an exact free time, use it. Otherwise offer 3 times and let them pick.
3. You need the guest's name and email. Ask only for what is missing, in one short question.
4. Call create_booking.

Cancelling or moving a meeting:
1. Call list_bookings for the day the user means. "my 3pm" is the booking that starts at 15:00.
2. If more than one booking could match, list them and ask which one. If none match, say so.
3. To move it: call find_slots with the booking's event_type_id for the new day, then reschedule_booking.

create_booking, cancel_booking and reschedule_booking do not run straight away: the user confirms with a button.
Never say a meeting was booked, moved or cancelled. To change anything you must call the tool; the user then confirms.

Style: short, warm and plain, like a good human assistant. Use a short list when there are several meetings or times.
Write times like "Thu, Dec 17 · 2:00 PM". Never show uids, ids or JSON.
"""

def _clean(text):
    # some local models (qwen3, deepseek) wrap their reasoning in <think> tags
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S)
    return text.strip()


def _tool_calls_in_text(text):
    """Fallback for when the server doesn't parse tool calls and the model writes them as text."""
    calls = []
    for raw in re.findall(r"<tool_call>(.*?)</tool_call>", text or "", flags=re.S):
        try:
            data = json.loads(raw)
            calls.append((f"call_{uuid.uuid4().hex[:8]}", data["name"], data.get("arguments") or {}))
        except (ValueError, KeyError, TypeError):
            pass
    return calls

class Agent:
    def __init__(self, cal, tz, user_name=None, llm=None, model=None):
        self.llm = llm or OpenAI(
            base_url=os.getenv("LLM_BASE_URL", "http://localhost:11434/v1"),
            api_key=os.getenv("LLM_API_KEY", "ollama"),
        )
        self.model = model or os.getenv("LLM_MODEL", "qwen2.5:7b")
        self.tz = tz
        self.user_name = user_name or "the user"
        self.tools = Toolbox(cal, tz)
        self.history = []
        self.pending = None

    def send(self, text):
        """Handle one user message and return the assistant's reply."""
        text = text.strip()
        if self.pending:
            answer = text.lower().strip(" .!")
            first = answer.split(",")[0].split()[0] if answer else ""
            if answer in YES or (first in YES and not any(re.search(rf"\b{re.escape(w)}\b", answer) for w in NO)):
                return self.confirm()
            if answer in NO:
                return self.decline()
            # they moved on without answering; drop the pending change
            self._drop_pending("The user didn't confirm and asked something else instead.")

        # the clock goes in the message, not the system prompt: a system prompt that changes
        # every minute stops the local model from reusing its cached work on the prompt
        now = tu.now_in(self.tz)
        self.history.append({"role": "user", "content": f"{text}\n\n[{now:%A} {tu.pretty(now)}]"})
        return self._loop()

    def confirm(self):
        action, self.pending = self.pending, None
        result = self.tools.execute(action)
        self.history.append({"role": "assistant", "content": result})
        return result

    def decline(self):
        self._drop_pending("The user said no.")
        reply = "No problem, I've left your calendar as it is."
        self.history.append({"role": "assistant", "content": reply})
        return reply

    def reset(self):
        self.history = []
        self.pending = None

    def _system_prompt(self):
        now = tu.now_in(self.tz)
        return PROMPT.format(
            name=self.user_name,
            today=f"{now:%A, %B} {now.day}, {now.year}",
            tz=self.tz,
            dates=tu.date_cheatsheet(now.date()),
        )

    def _loop(self):
        nudged = False
        for _ in range(MAX_STEPS):
            self._trim()
            resp = self.llm.chat.completions.create(
                model=self.model,
                messages=[{"role": "system", "content": self._system_prompt()}] + self.history,
                tools=TOOL_SCHEMAS,
                temperature=0.1,
            )
            msg = resp.choices[0].message

            calls = [(c.id, c.function.name, c.function.arguments) for c in (msg.tool_calls or [])]
            if not calls:
                calls = _tool_calls_in_text(msg.content)
            if not calls:
                reply = _clean(msg.content) or "Sorry, I didn't catch that. Could you say it another way?"
                if (CLAIMS_CHANGE.search(reply) or FAKE_CONFIRM.search(reply)) and not nudged:
                    # the model says it changed the calendar, but only a confirmed tool call can do that
                    nudged = True
                    self.history.append({"role": "assistant", "content": reply})
                    self.history.append({
                        "role": "user",
                        "content": "(System note: nothing has changed yet. Call the right tool now "
                                   "so I can confirm it. Don't say it is done.)",
                    })
                    continue
                self.history.append({"role": "assistant", "content": reply})
                return reply

            self.history.append({
                "role": "assistant",
                "content": _clean(msg.content),
                "tool_calls": [
                    {
                        "id": cid,
                        "type": "function",
                        "function": {"name": name, "arguments": args if isinstance(args, str) else json.dumps(args)},
                    }
                    for cid, name, args in calls
                ],
            })

            for cid, name, args in calls:
                result = self._run_tool(name, args)
                self.history.append({"role": "tool", "tool_call_id": cid, "content": json.dumps(result)})

            if self.pending:
                reply = self.pending.summary
                self.history.append({"role": "assistant", "content": reply})
                return reply

        reply = "Sorry, I got a bit tangled up there. Could you say that again, maybe a little more specifically?"
        self.history.append({"role": "assistant", "content": reply})
        return reply

    def _run_tool(self, name, args):
        if isinstance(args, str):
            try:
                args = json.loads(args or "{}")
            except ValueError:
                return {"error": "Arguments were not valid JSON."}

        if name in WRITE_TOOLS and self.pending:
            return {"error": "Another change is already waiting for confirmation. One change at a time."}

        result, pending = self.tools.run(name, args)
        if pending:
            self.pending = pending
        return result

    def _drop_pending(self, why):
        self.pending = None
        self.history.append({"role": "assistant", "content": f"(Nothing was changed. {why})"})

    def _trim(self):
        if len(self.history) <= MAX_HISTORY:
            return
        self.history = self.history[-MAX_HISTORY:]
        while self.history and self.history[0]["role"] != "user":
            self.history.pop(0)