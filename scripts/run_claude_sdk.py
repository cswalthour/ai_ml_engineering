# libraries supporting env setup
import os
import sys
from dotenv import load_dotenv
from anthropic import Anthropic

# load environment variables
load_dotenv()

# load custom modules from src directory
from config import get_api_key, load_api_config
from utils.utils_claude import claude_execute, generate_dataset

# define api config path
API_CONFIG_YML_PATH = "src/config/api_config.yml"

# define exit commands
EXIT_COMMANDS = frozenset({"exit", "quit", "q"})

# main function
def main() -> None:

    # load model from api config (source of truth)
    model = load_api_config(API_CONFIG_YML_PATH, "claude")["model"]

    # create claude client
    claude_client = Anthropic(api_key=get_api_key(API_CONFIG_YML_PATH, "claude"))

    # initialize conversation
    conversation: list = []

    print(f"Model: {model}")
    print("Interactive Claude (Anthropic API). Type a message; use exit, quit, or q to stop.\n")

    while True:
        try:
            user_message = input("You: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nBye.")
            sys.exit(0)

        if not user_message:
            continue

        if user_message.lower() in EXIT_COMMANDS:
            print("Bye.")
            break

        # generate dataset if command is given
        if "generate dataset" in user_message.lower():
            generate_dataset(claude_client, model)
            continue

        print("Claude:")
        conversation = claude_execute(claude_client, conversation, user_message, model)
        print()


if __name__ == "__main__":
    main()
