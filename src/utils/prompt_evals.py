# import from 3rd party
from anthropic import Anthropic
import json
from pathlib import Path

# import custom modules
from utils.claude import add_message, add_assistant_message
from config import get_api
from utils.claude_skills.str_data import detect_persona, build_system_parameter

# define path to api config
API_CONFIG_PATH = str(Path(__file__).resolve().parents[1] / "config" / "api_config.yml")

# max attempts per test case before it is left ungraded
MAX_ATTEMPTS = 3

# path to the generated dataset (src/data/dataset.json)
DATASET_PATH = Path(__file__).resolve().parents[1] / "data" / "dataset.json"

# method to check whether a usable dataset (a list of dicts) already exists
def dataset_is_valid(path: Path = DATASET_PATH) -> bool:
    try:
        with open(path, 'r') as f:
            data = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return False
    return isinstance(data, list) and len(data) > 0 and all(isinstance(d, dict) for d in data)

# method to generate a dataset of prompt evals by asking the model for it
def generate_dataset(client: Anthropic, api_name: str, path: Path = DATASET_PATH):

    prompt = """

    Generate an evaluation dataset for a prompt evaluation. The dataset will be used to evaluate prompts that generate Python, JSON, or Regex specifically for AWS-related tasks. Generate an array of JSON objects, each representing task that requires Python, JSON, or a Regex to complete.

    Example output:
    ```json
    [
        {
            "task": "Description of task"
        },
        ...additional
    ]
    ```

    * Focus on tasks that can be solved by writing a single Python function, a single JSON object, or a single regex
    * Focus on tasks that do not require writing much code

    Please generate 3 objects.

    """

    # invoke the client
    response = invoke_client(client, api_name, prompt)

    # strip markdown code fences if present
    response = response.strip()
    if response.startswith("```"):
        response = response.split("\n", 1)[-1]
    if response.endswith("```"):
        response = response.rsplit("```", 1)[0]

    # parse the reply; raises if the model did not return valid json
    dataset = json.loads(response)

    # ensure the dataset is a list of dicts
    if not isinstance(dataset, list) or not all(isinstance(d, dict) for d in dataset):
        raise ValueError("Dataset is not a list of dicts")

    # make directory if it doesn't exist and write the dataset
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, 'w') as f:
        json.dump(dataset, f, indent=4)

    return print(f"Dataset generated and saved to {path}")

# method to invoke client
def invoke_client(client: Anthropic, api_name: str, user_message: str,\
     temp: float | None = None, stop_seq: list[str] | None = None,
     detect_persona_in_message: bool = True):

    # load the api config
    api_config = get_api(API_CONFIG_PATH, f"{api_name}")

    # define the conversation to be persisted across calls
    conversation = api_config["conversation"]

    # add the user message to the conversation
    add_message(conversation, user_message)

    # build system parameter from the persona (if any); skipped for internal prompts such as
    # grading, whose text includes model output that could contain persona phrases
    system_parameter = build_system_parameter(detect_persona(user_message)) if detect_persona_in_message else []

    # extract certain api components to be persisted as params for the client
    additional_params = {
        "model": api_config["model"],
        "max_tokens": api_config["max_tokens"],
        "temperature": temp if temp is not None else api_config["temperature"],
        "stop_sequences": stop_seq or api_config["stop_sequences"],
        "system": system_parameter,
    }

    # drop unset/empty values; the api rejects nulls and prefill is not a request parameter
    additional_params = {k: v for k, v in additional_params.items() if v not in (None, [], "")}

    # stream the response with the claude client and parmas 
    # parmas include model, max_tokens, and conversation history
    # messages include cleaned user message and system parameter (if any)
    with client.messages.stream(**additional_params, messages=conversation) as stream:
        # stream the response
        for text in stream.text_stream:
            print(text, end="", flush=True)

    # collect the complete response once streaming has finished
    final_message = stream.get_final_message()

    # append the assistant's reply so the next turn has the full history
    response_text = "".join(block.text for block in final_message.content if block.type == "text")
    if response_text:
        add_assistant_message(conversation, response_text)

    # return the response text
    return response_text

# method to run static prompt and invoking client
def run_static_prompt(client: Anthropic, api_name: str, test_case: dict | None = None, user_message: str | None = None):
    
    """Merges the prompt and test case input, then returns the result"""
    
    prompt = f"""

    Please solve the following task:

    {test_case["task"]}
    
    """

    # invoke the client (use prompt if user_message is None)
    return invoke_client(client, api_name, prompt if user_message is None else user_message)    

# method to run test case
def run_test_case(client: Anthropic, api_name: str, test_case: dict | None = None, user_message: str | None = None):

    """Calls run_prompt, then grades the result"""
    output = run_static_prompt(client, api_name, test_case, user_message)

    # grade the output
    output_graded = grade_output(client, api_name, test_case, output)
    
    return {
        "output": output,
        "test_case": test_case,
        "score": int(output_graded["score"]),
        "strengths": output_graded["strengths"],
        "weaknesses": output_graded["weaknesses"],
        "reasoning": output_graded["reasoning"],
    }

# method to leverage model for grading
def grade_output(client: Anthropic, api_name: str, test_case: dict | None = None, output: str | None = None):
    
     # Create evaluation prompt
    eval_prompt = f"""
        You are an expert code reviewer. Evaluate this AI-generated solution.
        
        Task: {test_case["task"]}
        Solution: {output}
        
        Provide your evaluation as a structured JSON object with:
        - "strengths": An array of 1-3 key strengths
        - "weaknesses": An array of 1-3 key areas for improvement  
        - "reasoning": A concise explanation of your assessment
        - "score": A number between 1-10
    """

    # invoke the client to grade the output
    reply = invoke_client(client, api_name, eval_prompt, detect_persona_in_message=False)

    # parse the reply into a dict; take the outermost {...} so code fences or extra text are ignored
    start, end = reply.find("{"), reply.rfind("}")
    if start == -1 or end <= start:
        raise ValueError(f"Grader reply did not contain a JSON object: {reply[:200]!r}")
    graded = json.loads(reply[start:end + 1])

    # make sure the fields run_test_case reads are present
    missing = {"score", "strengths", "weaknesses", "reasoning"} - graded.keys()
    if missing:
        raise ValueError(f"Grader reply is missing fields: {sorted(missing)}")

    return graded

# method to run evaluation
def run_eval(client: Anthropic, api_name: str, dataset: str, user_message: str | None = None):
    """Loads the dataset and calls run_test_case with each case"""

    # load the dataset 
    with open(dataset, 'r') as f:
        dataset = json.load(f)

    results = []

    # run each test case, retrying a case (not the whole set) if its grade is unusable
    for test_case in dataset:
        result = None
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                result = run_test_case(client, api_name, test_case, user_message)
            except ValueError as e:
                # grader reply was not valid json or was missing fields
                print(f"\nAttempt {attempt}/{MAX_ATTEMPTS} failed to grade: {e}")
                continue

            # accept the grade only if the score is within 1-10
            if result["score"] is not None and 0 < result["score"] <= 10:
                break
            print(f"\nAttempt {attempt}/{MAX_ATTEMPTS} gave an invalid score: {result['score']}")
            result = None

        # record the case; an ungraded case keeps score None and is excluded from the average
        if result is None:
            print(f"\nGiving up on test case after {MAX_ATTEMPTS} attempts: {test_case['task'][:60]}")
            result = {"output": None, "test_case": test_case, "score": None}
        results.append(result)

    # define the average score over graded cases
    scores = [r["score"] for r in results if r["score"] is not None]
    average_score = sum(scores) / len(scores) if scores else None

    # print the average score
    print(f"\nAverage score: {average_score} ({len(scores)}/{len(results)} cases graded)")

    # return the results
    return results
