import json
from dotenv import load_dotenv
from cal_com import CalClient
from tools import Toolbox

load_dotenv()
cal = CalClient()
box = Toolbox(cal, "America/Phoenix")

def show(name, args):
    result, pending = box.run(name, args)
    print(f"\n== {name} {args}")
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return pending

def count():
    return len(cal.list_bookings(status="upcoming"))

print("bookings before:", count())

# --- things that should be REFUSED (no pending action) ---
show("create_booking", {"event_type_id": 8268242, "start": "2026-12-15T14:00",   # taken
                        "attendee_name": "Sam", "attendee_email": "sam@example.com"})
show("create_booking", {"event_type_id": 8268242, "start": "2026-12-17T14:00",
                        "attendee_name": "Sam", "attendee_email": "sam at example"})
show("cancel_booking", {"uid": "booking_123"})                                    # made-up uid

# --- a valid booking: prepared, NOT created yet ---
p = show("create_booking", {"event_type_id": 8268242, "start": "2026-12-17T14:00",
                            "attendee_name": "Sam Lee", "attendee_email": "ushneshad16@gmail.com"})
print("pending?", p is not None, "| bookings now:", count())     # count unchanged

# --- the user clicks Confirm ---
print(box.execute(p))
print("bookings after create:", count())                          # +1

# --- move it ---
listing, _ = box.run("list_bookings", {"date_from": "2026-12-17"})
sam = next(b for b in listing["bookings"] if b["with"] == "Sam Lee")
p = show("reschedule_booking", {"uid": sam["uid"], "new_start": "2026-12-17T15:30"})
print(box.execute(p))

# --- cancel it, using whatever uid it has now ---
listing, _ = box.run("list_bookings", {"date_from": "2026-12-17"})
sam = next(b for b in listing["bookings"] if b["with"] == "Sam Lee")
p = show("cancel_booking", {"uid": sam["uid"]})
print(box.execute(p))
print("bookings at the end:", count())                            # back to the start