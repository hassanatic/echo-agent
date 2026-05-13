"""
cli.py — terminal interface for testing Echo locally.
Run with: python main.py --cli
"""

from core.agent import EchoAgent


def run_cli():
    print("Echo Agent — CLI mode")
    print("Type 'quit' to exit, 'reset' to clear short-term memory\n")

    agent = EchoAgent()

    while True:
        try:
            user_input = input("You: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nGoodbye.")
            break

        if not user_input:
            continue
        if user_input.lower() == "quit":
            print("Goodbye.")
            break
        if user_input.lower() == "reset":
            agent.stm.clear()
            print("Short-term memory cleared.\n")
            continue

        response = agent.chat(user_input)
        print(f"\nEcho: {response}\n")
