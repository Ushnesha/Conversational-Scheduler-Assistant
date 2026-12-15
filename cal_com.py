# calcom.py
import os
import requests

BASE_URL = "https://api.cal.com/v2"

# cal.com pins response formats per endpoint with this header
BOOKINGS_VERSION = "2024-08-13"
SLOTS_VERSION = "2024-09-04"
EVENT_TYPES_VERSION = "2024-06-14"


class CalError(Exception):
    pass


class CalClient:
    def __init__(self, api_key=None):
        self.api_key = api_key or os.environ["CAL_API_KEY"]
        self.session = requests.Session()
        self.session.headers["Authorization"] = f"Bearer {self.api_key}"

    def _request(self, method, path, version, **kwargs):
        headers = {"cal-api-version": version}
        # reads are safe to repeat, so retry once; never retry a write (it may have gone through)
        attempts = 2 if method == "GET" else 1
        for attempt in range(attempts):
            try:
                resp = self.session.request(
                    method, BASE_URL + path, headers=headers, timeout=(10, 30), **kwargs
                )
                break
            except requests.RequestException as e:
                if attempt + 1 < attempts:
                    continue
                if method == "GET":
                    raise CalError("cal.com is slow or unreachable right now. Please try again in a moment.") from e
                raise CalError(
                    "cal.com didn't answer in time, so I can't tell if the change went through. "
                    "Check the calendar before trying again."
                ) from e

        try:
            body = resp.json()
        except ValueError:
            raise CalError(f"cal.com returned {resp.status_code} with no JSON body")

        if not resp.ok or body.get("status") == "error":
            err = body.get("error") or {}
            message = err.get("message") if isinstance(err, dict) else str(err)
            raise CalError(message or f"cal.com request failed ({resp.status_code})")

        return body.get("data")

    # --- account ---

    def me(self):
        return self._request("GET", "/me", BOOKINGS_VERSION)

    def get_event_types(self):
        data = self._request("GET", "/event-types", EVENT_TYPES_VERSION)
        return [e for e in data if not e.get("hidden")]

    # --- bookings ---

    def list_bookings(self, status="upcoming", after=None, before=None):
        params = {"status": status}
        if after:
            params["afterStart"] = after
        if before:
            params["beforeEnd"] = before
        return self._request("GET", "/bookings", BOOKINGS_VERSION, params=params)

    def create_booking(self, event_type_id, start_utc, name, email, tz, notes=None):
        payload = {
            "eventTypeId": event_type_id,
            "start": start_utc,
            "attendee": {"name": name, "email": email, "timeZone": tz},
        }
        if notes:
            payload["bookingFieldsResponses"] = {"notes": notes}
        return self._request("POST", "/bookings", BOOKINGS_VERSION, json=payload)

    def cancel_booking(self, uid, reason=None):
        payload = {"cancellationReason": reason or "Cancelled via assistant"}
        return self._request("POST", f"/bookings/{uid}/cancel", BOOKINGS_VERSION, json=payload)

    def reschedule_booking(self, uid, new_start_utc, reason=None):
        payload = {"start": new_start_utc}
        if reason:
            payload["reschedulingReason"] = reason
        return self._request("POST", f"/bookings/{uid}/reschedule", BOOKINGS_VERSION, json=payload)

    # --- availability ---

    def get_slots(self, event_type_id, start_date, end_date, tz):
        params = {
            "eventTypeId": event_type_id,
            "start": start_date,
            "end": end_date,
            "timeZone": tz,
        }
        return self._request("GET", "/slots", SLOTS_VERSION, params=params)


def summarize_booking(b):
    """Cut a raw booking down to what the LLM actually needs."""
    return {
        "uid": b["uid"],
        "title": b["title"],
        "start": b["start"],
        "end": b["end"],
        "status": b["status"],
        "attendees": [{"name": a["name"], "email": a["email"]} for a in b.get("attendees", [])],
    }