"""Same assistant in the terminal.  Run with:  python cli.py"""
from dotenv import load_dotenv

from agent import Agent
from cal_com import CalClient


def main():
    load_dotenv()
    cal = CalClient()
    me = cal.me()
    agent = Agent(cal, me["timeZone"], user_name=me.get("name"))

    print(f"Cal Assistant ({me['timeZone']}). Type 'quit' to exit.\n")
    while True:
        try:
            text = input("you › ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if text.lower() in {"quit", "exit"}:
            break
        if not text:
            continue
        print(f"\nassistant › {agent.send(text)}")
        if agent.pending:
            print("            (reply yes or no)")
        print()


if __name__ == "__main__":
    main()