from dotenv import load_dotenv
from cal_com import CalClient, summarize_booking

load_dotenv()
cal = CalClient()

print("ME:", cal.me()["timeZone"])
print("EVENT TYPES:", [(e["id"], e["title"]) for e in cal.get_event_types()])

for b in cal.list_bookings():
    print("BOOKING:", summarize_booking(b))

slots = cal.get_slots(8268242, "2026-12-15", "2026-12-16", "America/Phoenix")
print("SLOTS:", slots)

# r = cal.reschedule_booking("2xBJmKroBprrbiLB6KNteC", "2026-12-16T20:00:00Z", "testing reschedule")
# print("RESCHEDULED:", summarize_booking(r))

# for b in cal.list_bookings():
#     print("AFTER:", b["uid"], b["start"], b["status"])

cal.cancel_booking("5cnnk3kwuDYqLcF6GNJX5D", "testing cancel")
print("CANCELLED")

for b in cal.list_bookings():
    print("AFTER CANCEL:", b["uid"], b["start"], b["status"])