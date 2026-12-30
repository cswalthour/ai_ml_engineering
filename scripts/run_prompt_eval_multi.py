# import necessary libraries
import argparse
from anthropic import Anthropic
import sys

# import custom libraries
from config import get_api
from utils.prompt_eng import run_prompt_and_evaluate

# define file path to api config (same convention as run_prompt_evals.py)
API_CONFIG_PATH = "src/config/api_config.yml"

# define exit commands
EXIT_COMMANDS = ["exit", "quit", "q"]


# build the evaluator used by run_prompt_and_evaluate
def build_evaluator(client: Anthropic):
    """
    run_prompt_and_evaluate expects an object with generate_dataset(...) and
    run_evaluation(...). The anthropic SDK does not ship a PromptEvaluator, and
    none exists in this repo, so supply one here.
    """

    try:
        evaluator = client.PromptEvaluator(max_concurrent_tasks=5)
    except Exception as e:
        raise NotImplementedError(
            "No PromptEvaluator available: implement build_evaluator() to return an "
            "object exposing generate_dataset() and run_evaluation()."
        ) from e

    return evaluator


# define prompt engineering method
def prompt_engineering(api_name: str):
    """
    Prompt engineering method
    """

    # load api config for the requested api (key resolved from the environment)
    api_config = get_api(API_CONFIG_PATH, api_name)

    # create claude client
    client = Anthropic(api_key=api_config["key"])

    # create prompt evaluator
    evaluator = build_evaluator(client)

    while True:
        try:
            raw = input("You (Enter = use dataset prompt): ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nBye.")
            sys.exit(0)

        if raw.lower() in EXIT_COMMANDS:
            print("Bye.")
            break

        # empty input -> None, so the dataset evaluation runs
        user_message = raw or None

        print("Claude:")

        try:
            results = run_prompt_and_evaluate(evaluator, client, api_name, user_message)

            # a user message returns response text (already streamed); an evaluation returns results
            if user_message is None:
                print(results)
            print("\n")

        except Exception as e:
            print(f"Error: {e}")
            continue


# define argument parser method
def define_args():
    """
    Define argument parser method
    """
    parser = argparse.ArgumentParser()
    parser.add_argument("--api_config", type=str, required=True)
    return parser.parse_args()


# define main execution block
if __name__ == "__main__":

    args = define_args()
    prompt_engineering(args.api_config)
