# load standard libraries
from pathlib import Path
from typing import Any

# load third party libraries
from anthropic import Anthropic

# load custom libraries
from config import load_config_section
from utils.prompt_evals import invoke_client

# define file paths (resolved relative to this file, so they work from any cwd)
SRC_DIR = Path(__file__).resolve().parents[1]
STRUCTURED_DATA_CONFIG_PATH = str(SRC_DIR / "config" / "str_data.yml")
DATA_DIR = SRC_DIR / "data"

# default evaluation section in str_data.yml
DEFAULT_SECTION = "daily_meal_plan"


# build the dataset file path for a config section
def dataset_path(section_name: str) -> Path:
    return DATA_DIR / f"{section_name}.jsonl"


# define evaluation dataset generator method
def generate_eval_dataset(evaluator: Any, section_name: str = DEFAULT_SECTION):

    """
    Evaluation dataset generator method
    """

    # load structured data from config file
    structured_data = load_config_section(STRUCTURED_DATA_CONFIG_PATH, section_name)

    # the yaml holds a list of single-key mappings; the evaluator expects one dict
    prompt_input_specs = {}
    for spec in structured_data["prompt_input_specs"]:
        prompt_input_specs.update(spec)

    # make sure the output folder exists
    DATA_DIR.mkdir(parents=True, exist_ok=True)

    # leverage the evaluator's generate_dataset method to generate a dataset
    dataset = evaluator.generate_dataset(
        task_description=structured_data["task_description"],
        prompt_input_specs=prompt_input_specs,
        output_file=str(dataset_path(section_name)),
        num_cases=3,
    )

    return dataset


# define method to run a prompt
def run_prompt(client: Anthropic, api_name: str, prompt_inputs: dict) -> str:

    prompt = f"""
        What should this person eat?

        - Height: {prompt_inputs["height"]}
        - Weight: {prompt_inputs["weight"]}
        - Goal: {prompt_inputs["goal"]}
        - Dietary restrictions: {prompt_inputs["restrictions"]}

    """

    # each call is an independent conversation, and returns the response text
    return invoke_client(client, api_name, prompt, detect_persona_in_message=False)


# define method to run prompt and evaluate results
def run_prompt_and_evaluate(
    evaluator: Any,
    client: Anthropic,
    api_name: str,
    user_message: str | None = None,
    section_name: str = DEFAULT_SECTION,
):

    """
    Run prompt and evaluate results method

    No user message: generate the dataset (if missing) and run the evaluation.
    User message: send it to the model once and return the response text.
    """

    if user_message is not None:
        return invoke_client(client, api_name, user_message)

    # generate evaluation dataset only when it doesn't exist yet
    dataset_file = dataset_path(section_name)
    if not dataset_file.exists():
        generate_eval_dataset(evaluator, section_name)

    # run evaluation
    results = evaluator.run_evaluation(
        run_prompt_function=lambda inputs: run_prompt(client, api_name, inputs),
        dataset_file=str(dataset_file),
        extra_criteria=f"""The output should include:
        - Daily caloric total
        - Macronutrient breakdown
        - Meals with exact foods, portions, and timing for {api_name}
        """,
    )

    return results
