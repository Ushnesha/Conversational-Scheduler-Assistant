import json
from dotenv import load_dotenv
from cal_com import CalClient
from tools import Toolbox

load_dotenv()
box = Toolbox(CalClient(), "America/Phoenix")

def show(name, args):
    result, pending = box.run(name, args)
    print(f"\n== {name} {args}")
    print(json.dumps(result, indent=2))

show("get_event_types", {})
show("list_bookings", {})                                    # next 2 weeks
show("list_bookings", {"date_from": "2026-12-15"})           # just Tuesday
show("find_slots", {"event_type_id": 8268242, "date": "2026-12-15", "part_of_day": "afternoon"})
show("find_slots", {"event_type_id": 8268242, "date": "2026-12-19"})   # Saturday, should be empty

# mistakes the model might make: these should come back as errors, not crashes
show("find_slots", {"date": "2026-12-15"})                   # missing event_type_id
show("find_slots", {"event_type_id": 999, "date": "2026-12-15"})
show("list_bookings", {"date_from": "Thursday"})
show("make_coffee", {})