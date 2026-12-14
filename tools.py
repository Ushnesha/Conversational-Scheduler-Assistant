"""The tools the LLM can call, and the code that runs them.

Read tools (event types, slots, bookings) run straight away.
Write tools (create, cancel, reschedule) are only *prepared* here: they are
validated and turned into a PendingAction that the user has to confirm.
The model can't change the calendar on its own.
"""
import inspect
import json
import re
from dataclasses import dataclass, field
from datetime import timedelta

import timeutils as tu
from cal_com import CalError

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
WRITE_TOOLS = {"create_booking", "cancel_booking", "reschedule_booking"}

def _fn(name, description, properties, required=()):
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {"type": "object", "properties": properties, "required": list(required)},
        },
    }


LOCAL_TIME = {"type": "string", "description": "Local time, format YYYY-MM-DDTHH:MM"}
DAY = {"type": "string", "description": "Date, format YYYY-MM-DD"}

TOOL_SCHEMAS = [
    _fn(
        "get_event_types",
        "List the kinds of meetings the user offers (e.g. 15 min, 30 min) with their ids.",
        {},
    ),
    _fn(
        "find_slots",
        "Find free times on one day for an event type.",
        {
            "event_type_id": {"type": "integer"},
            "date": DAY,
            "part_of_day": {"type": "string", "enum": ["morning", "afternoon", "evening", "any"]},
            "after": {"type": "string", "description": "Only times after this, format HH:MM"},
        },
        ["event_type_id", "date"],
    ),
    _fn(
        "list_bookings",
        "List the user's meetings. Leave both dates out for the next two weeks.",
        {"date_from": DAY, "date_to": DAY},
    ),
    _fn(
        "create_booking",
        "Book a meeting. The user will be asked to confirm before it is created.",
        {
            "event_type_id": {"type": "integer"},
            "start": LOCAL_TIME,
            "attendee_name": {"type": "string"},
            "attendee_email": {"type": "string"},
            "notes": {"type": "string", "description": "Optional context, e.g. 'Intro with candidate'"},
        },
        ["event_type_id", "start", "attendee_name", "attendee_email"],
    ),
    _fn(
        "cancel_booking",
        "Cancel a meeting by its uid from list_bookings. The user will be asked to confirm.",
        {"uid": {"type": "string"}, "reason": {"type": "string"}},
        ["uid"],
    ),
    _fn(
        "reschedule_booking",
        "Move a meeting (uid from list_bookings) to a new time. The user will be asked to confirm.",
        {"uid": {"type": "string"}, "new_start": LOCAL_TIME, "reason": {"type": "string"}},
        ["uid", "new_start"],
    ),
]

@dataclass
class PendingAction:
    tool: str
    summary: str
    params: dict = field(default_factory=dict)


class ToolError(Exception):
    """Something the model did wrong. The message goes back to the model so it can fix it."""

class Toolbox:
    def __init__(self, cal, tz):
        self.cal = cal
        self.tz = tz
        self.known = {}  # uid -> raw booking, filled whenever we list bookings
        self.stale = False  # True after a change, until bookings are listed again
        self._event_types = None

    def run(self, name, args):
        """Returns (result_for_model, pending_action_or_None)."""
        handler = getattr(self, f"_tool_{name}", None)
        if handler is None:
            return {"error": f"There is no tool called {name}."}, None
        args = args or {}
        try:
            inspect.signature(handler).bind(**args)
        except TypeError as e:
            # e.g. "missing a required argument: 'event_type_id'"
            return {"error": f"Wrong arguments for {name}: {e}"}, None
        try:
            out = handler(**args)
        except (ToolError, ValueError) as e:
            return {"error": str(e)}, None
        except CalError as e:
            return {"error": f"cal.com said: {e}"}, None

        if isinstance(out, PendingAction):
            return {"status": "waiting_for_user_confirmation", "summary": out.summary}, out
        return out, None

    def execute(self, action):
        """Actually perform a confirmed action. Returns text for the chat."""
        p = action.params
        # the calendar is about to change: make the model look again before touching another booking
        self.known = {}
        self.stale = True
        try:
            if action.tool == "create_booking":
                b = self.cal.create_booking(
                    p["event_type_id"], p["start_utc"], p["name"], p["email"], self.tz, p.get("notes")
                )
                self.known[b["uid"]] = b
                text = f"Booked: {p['label']}."
                if b.get("meetingUrl"):
                    text += f"\n\nVideo link: {b['meetingUrl']}"
                return text

            if action.tool == "cancel_booking":
                self.cal.cancel_booking(p["uid"], p.get("reason"))
                self.known.pop(p["uid"], None)
                return f"Cancelled: {p['label']}."

            if action.tool == "reschedule_booking":
                b = self.cal.reschedule_booking(p["uid"], p["start_utc"], p.get("reason"))
                self.known.pop(p["uid"], None)
                self.known[b["uid"]] = b
                return f"Moved: {p['label']}."
        except CalError as e:
            return f"cal.com didn't accept that: {e}"

        return "I don't know how to do that."

    def _tool_get_event_types(self):
        return {
            "event_types": [
                {"id": e["id"], "title": e["title"], "minutes": e["lengthInMinutes"]}
                for e in self.event_types()
            ]
        }

    def _tool_find_slots(self, event_type_id, date, part_of_day="any", after=None):
        self._event_type(event_type_id)
        day = tu.as_date(date)
        by_day = self._slots(event_type_id, day, day + timedelta(days=7))

        todays = [s for s in by_day.get(day, []) if tu.in_window(s, part_of_day, after)]
        result = {
            "date": f"{day:%A} {day.isoformat()}",
            "free_times": [{"start": tu.local_string(s), "label": tu.clock(s)} for s in todays[:8]],
        }
        if len(todays) > 8:
            result["more_free_times"] = len(todays) - 8
        if not todays:
            later = [d for d in sorted(by_day) if d > day and by_day[d]]
            result["note"] = "No free times that match on this day."
            if later:
                result["next_day_with_free_times"] = f"{later[0]:%A} {later[0].isoformat()}"
        return result

    def _tool_list_bookings(self, date_from=None, date_to=None):
        today = tu.now_in(self.tz).date()
        start = tu.as_date(date_from) if date_from else today
        end = tu.as_date(date_to) if date_to else (start if date_from else today + timedelta(days=13))

        self.stale = False
        raw = list(self.cal.list_bookings(status="upcoming") or [])
        if start < today:
            raw += self.cal.list_bookings(status="past") or []

        rows = []
        for b in raw:
            if b.get("status") == "cancelled":
                continue
            local = tu.to_local(b["start"], self.tz)
            if start <= local.date() <= end:
                self.known[b["uid"]] = b
                rows.append((local, b))
        rows.sort(key=lambda r: r[0])

        return {
            "from": start.isoformat(),
            "to": end.isoformat(),
            "bookings": [
                {
                    "uid": b["uid"],
                    "when": tu.pretty(local),
                    "start": tu.local_string(local),
                    "minutes": b.get("duration"),
                    "title": b["title"],
                    "with": ", ".join(a["name"] for a in b.get("attendees", [])),
                    "event_type_id": b.get("eventTypeId"),
                }
                for local, b in rows
            ],
        }

    def _tool_create_booking(self, event_type_id, start, attendee_name, attendee_email, notes=None):
        et = self._event_type(event_type_id)
        if not attendee_name.strip():
            raise ToolError("The guest's name is missing. Ask the user for it.")
        if not EMAIL_RE.match(attendee_email.strip()):
            raise ToolError(f"'{attendee_email}' doesn't look like an email address. Ask the user for it.")

        when = tu.parse_local(start, self.tz)
        self._check_free(event_type_id, when)

        label = f"{et['title']} with {attendee_name} ({attendee_email}) on {tu.pretty(when)}"
        return PendingAction(
            "create_booking",
            f"Book **{label}**?",
            {
                "event_type_id": event_type_id,
                "start_utc": tu.to_utc_string(when),
                "name": attendee_name.strip(),
                "email": attendee_email.strip(),
                "notes": notes,
                "label": label,
            },
        )

    def _tool_cancel_booking(self, uid, reason=None):
        b = self._booking(uid)
        label = self._describe(b)
        return PendingAction("cancel_booking", f"Cancel **{label}**?", {"uid": uid, "reason": reason, "label": label})

    def _tool_reschedule_booking(self, uid, new_start, reason=None):
        b = self._booking(uid)
        old = tu.to_local(b["start"], self.tz)
        new = tu.parse_local(new_start, self.tz)
        if new == old:
            raise ToolError("That's the time the meeting already has. Ask the user for a different time.")
        self._check_free(b["eventTypeId"], new)

        who = ", ".join(a["name"] for a in b.get("attendees", [])) or b["title"]
        label = f"meeting with {who} from {tu.pretty(old)} to {tu.pretty(new)}"
        return PendingAction(
            "reschedule_booking",
            f"Move **{label}**?",
            {"uid": uid, "start_utc": tu.to_utc_string(new), "reason": reason, "label": label},
        )
    
    def event_types(self):
        if self._event_types is None:
            self._event_types = self.cal.get_event_types()
        return self._event_types

    def _event_type(self, event_type_id):
        for e in self.event_types():
            if e["id"] == int(event_type_id):
                return e
        raise ToolError(f"No event type with id {event_type_id}. Call get_event_types to see the right ids.")

    def _slots(self, event_type_id, first_day, last_day):
        data = self.cal.get_slots(event_type_id, first_day.isoformat(), last_day.isoformat(), self.tz) or {}
        by_day = {}
        for slots in data.values():
            for s in slots:
                local = tu.to_local(s["start"], self.tz)
                by_day.setdefault(local.date(), []).append(local)
        return by_day

    def _check_free(self, event_type_id, when):
        free = self._slots(event_type_id, when.date(), when.date() + timedelta(days=1)).get(when.date(), [])
        if when in free:
            return
        nearby = sorted(free, key=lambda s: abs((s - when).total_seconds()))[:4]
        hint = ", ".join(tu.clock(s) for s in sorted(nearby)) if nearby else "none that day"
        raise ToolError(
            f"{tu.pretty(when)} is not free. Closest free times that day: {hint}. "
            "Tell the user and offer those."
        )

    def _booking(self, uid):
        if self.stale:
            # the model may still hold uids from before the change; show it the calendar as it is now
            current = self._tool_list_bookings(date_to=None)["bookings"]
            raise ToolError(
                "The calendar changed since you last listed bookings. Here they are now: "
                + json.dumps(current)
                + " Find the meeting the user means in this list and call the tool again with its uid."
            )
        if uid not in self.known:
            # the model may be holding an old uid, or one it made up; refresh once
            for b in self.cal.list_bookings(status="upcoming") or []:
                self.known[b["uid"]] = b
        if uid not in self.known:
            raise ToolError(
                f"I don't know a booking with uid '{uid}'. Call list_bookings and use a uid from its results."
            )
        return self.known[uid]

    def _describe(self, b):
        who = ", ".join(a["name"] for a in b.get("attendees", []))
        when = tu.pretty(tu.to_local(b["start"], self.tz))
        return f"meeting with {who} on {when}" if who else f"{b['title']} on {when}"