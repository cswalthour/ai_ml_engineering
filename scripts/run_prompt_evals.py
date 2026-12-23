# imports
from anthropic import Anthropic
from pathlib import Path
import argparse
import sys
import json

# import custom modules
from config import get_api
from utils.prompt_evals import generate_dataset, dataset_is_valid, run_eval

# define path to api config
API_CONFIG_PATH = "src/config/api_config.yml"

# define path to structured data config
STR_DATA_CONFIG_PATH = "src/config/str_data.yml"

# define path to dataset
DATASET_PATH = "src/data/dataset.json"

# define exit commands
EXIT_COMMANDS = frozenset({"exit", "quit", "q"})

# method to run prompt evals
def run_prompt_evals(api_name: str, prompt: str | None = None):
    
    # load the api config (claude)
    api_config = get_api(API_CONFIG_PATH, f"{api_name}")

    # parameters for claude client
    client_params = {
        "api_key": api_config["key"]
    }

    # create anthropic client
    client = Anthropic(**client_params)

    while True:
        try:
            raw = input("You (Enter = use dataset prompt): ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nBye.")
            sys.exit(0)

        if raw.lower() in EXIT_COMMANDS:
            print("Bye.")
            break

        # empty input -> None, so each test case builds its prompt from its task
        user_message = raw or None

        print("Claude:")

        # generate the dataset only if there is not already a usable one
        if not dataset_is_valid():
            print("Generating dataset...")
            generate_dataset(client, api_name)

        # run the evaluation
        output = run_eval(client, api_name, DATASET_PATH, user_message)
        
        # print the output
        # print(json.dumps(output, indent=2))

        print()

# define argparse
def define_args():
    parser = argparse.ArgumentParser(description='Run prompt evals')
    parser.add_argument('--api', type=str, required=True, help='The api to use')
    return parser.parse_args()

# code block to run the prompt evals
if __name__ == "__main__":
    args = define_args()
    run_prompt_evals(args.api, None)