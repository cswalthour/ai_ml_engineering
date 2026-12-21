# libraries supporting env setup
import os
import sys
from dotenv import load_dotenv
from anthropic import Anthropic
import argparse

# load environment variables
load_dotenv()

# load custom modules from src directory
from config import get_api
from utils.claude import claude_execute, generate_dataset

# define api config path
API_CONFIG_YML_PATH = "src/config/api_config.yml"

# define exit commands
EXIT_COMMANDS = frozenset({"exit", "quit", "q"})

# main function
def main(api_name: str) -> None:

    # load model from api config (source of truth)
    api_components = get_api(API_CONFIG_YML_PATH, api_name)

    # parameters for claude client
    claude_params = {
        "api_key": api_components["key"]
    }

    # create claude client
    claude_client = Anthropic(**claude_params)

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
            generate_dataset(claude_client, api_components["model"])
            continue

        print("Claude:")
        claude_execute(claude_client, api_name, user_message)
        print()

# method to permit args to be passed to the script
def parse_args() -> str:
    parser = argparse.ArgumentParser(description="Run Claude SDK")
    parser.add_argument("--api_name", type=str, choices=["claude"], default="claude", help="The name of the API to run")
    return parser.parse_args()

if __name__ == "__main__":
    args = parse_args()
    main(args.api_name)
