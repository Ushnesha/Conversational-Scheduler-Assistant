import json, os
from dotenv import load_dotenv
from openai import OpenAI
from datetime import date, timedelta

load_dotenv()
client = OpenAI(base_url=os.environ["LLM_BASE_URL"], api_key=os.environ["LLM_API_KEY"])

today = date(2026, 12, 12)  # later: date.today() in the user's timezone
upcoming = "\n".join(
    f"- {(today + timedelta(days=i)).strftime('%A %Y-%m-%d')}"
    + (" (today)" if i == 0 else " (tomorrow)" if i == 1 else "")
    for i in range(14)
)

tools = [{
    "type": "function",
    "function": {
        "name": "list_bookings",
        "description": "List the user's bookings between two dates.",
        "parameters": {
            "type": "object",
            "properties": {
                "date_from": {"type": "string", "description": "YYYY-MM-DD"},
                "date_to": {"type": "string", "description": "YYYY-MM-DD"},
            },
            "required": ["date_from", "date_to"],
        },
    },
}]

system_prompt = f"""You are a scheduling assistant for a busy founder.
Today is {today.strftime('%A %Y-%m-%d')}.

Upcoming dates:
{upcoming}

Rules:
- Always use the tools to answer questions about the calendar. Never guess.
- Resolve weekday names using the date list above. Never ask the user for a date in YYYY-MM-DD format.
"""

query1 = "what do I have tomorrow?"
query2 = "what's on my calendar monday?"

messages = [
    {"role": "system", "content": system_prompt},
    {"role": "user", "content": query1},
]

resp = client.chat.completions.create(
    model=os.environ["LLM_MODEL"],
    messages=messages,
    tools=tools,
    temperature=0.1,
)



msg = resp.choices[0].message
print(msg.tool_calls or msg.content)