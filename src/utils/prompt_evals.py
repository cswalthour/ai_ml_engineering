# import from 3rd party
from anthropic import Anthropic
import json
from pathlib import Path
import ast
import re
import subprocess
import sys
import tempfile

# import custom modules
from utils.claude import add_message, add_assistant_message
from config import get_api
from utils.claude_skills.str_data import detect_persona, build_system_parameter

# define path to api config
API_CONFIG_PATH = str(Path(__file__).resolve().parents[1] / "config" / "api_config.yml")

# max attempts per test case before it is left ungraded
MAX_ATTEMPTS = 3

# seconds a solution may run while its test cases execute
TEST_TIMEOUT_SECONDS = 5

# path to the generated dataset (src/data/dataset.json)
DATASET_PATH = Path(__file__).resolve().parents[1] / "data" / "dataset.json"

# formats a test case's answer can be written in
ALLOWED_FORMATS = {"python", "json", "regex"}

# method to check that one entry has valid test cases for its format
def entry_tests_are_valid(d: dict) -> bool:
    tests = d.get("tests")

    # python: needs the function name to call and cases of {"args": [...], "expected": value}
    if d["format"] == "python":
        return (
            isinstance(d.get("function"), str) and d["function"].isidentifier()
            and isinstance(tests, list) and len(tests) > 0
            and all(isinstance(t, dict) and isinstance(t.get("args"), list) and "expected" in t for t in tests)
        )

    # regex: cases of {"input": "text", "match": true/false}, checked with a full match
    if d["format"] == "regex":
        return (
            isinstance(tests, list) and len(tests) > 0
            and all(isinstance(t, dict) and isinstance(t.get("input"), str) and isinstance(t.get("match"), bool) for t in tests)
        )

    # json: no executable test cases; graded on syntax and by the model
    return True

# method to check that every dataset entry has a task, a valid format and valid test cases
def entries_are_valid(data) -> bool:
    return (
        isinstance(data, list) and len(data) > 0
        and all(
            isinstance(d, dict)
            and isinstance(d.get("task"), str)
            and d.get("format") in ALLOWED_FORMATS
            and entry_tests_are_valid(d)
            for d in data
        )
    )

# method to check whether a usable dataset already exists
def dataset_is_valid(path: Path = DATASET_PATH) -> bool:
    try:
        with open(path, 'r') as f:
            data = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return False
    return entries_are_valid(data)

# method to generate a dataset of prompt evals by asking the model for it
def generate_dataset(client: Anthropic, api_name: str, path: Path = DATASET_PATH):

    prompt = """

    Generate an evaluation dataset for a prompt evaluation. The dataset will be used to evaluate prompts that generate Python, JSON, or Regex specifically for AWS-related tasks. Generate an array of JSON objects, each representing task that requires Python, JSON, or a Regex to complete.

    Example output:
    ```json
    [
        {
            "task": "Write a Python function that returns True if a string is a valid AWS IAM username (1-64 characters of letters, digits and _+=,.@-), otherwise False",
            "format": "python",
            "function": "is_valid_iam_username",
            "tests": [
                {"args": ["alice_01"], "expected": true},
                {"args": [""], "expected": false},
                {"args": ["bad name"], "expected": false}
            ]
        },
        {
            "task": "Write a regex that matches a valid AWS account ID, which is exactly 12 digits",
            "format": "regex",
            "tests": [
                {"input": "123456789012", "match": true},
                {"input": "12345678901", "match": false},
                {"input": "12345678901a", "match": false}
            ]
        },
        {
            "task": "Create an IAM policy JSON document that grants s3:GetObject on all objects in a bucket named 'logs'",
            "format": "json"
        },
        ...additional
    ]
    ```

    * Every object must have "task" and "format". "format" must be one of "python", "json" or "regex", matching the kind of answer the task requires.
    * "python" objects must also have "function" (the exact function name the solution must use) and "tests": a list of {"args": [...], "expected": value} cases, using only JSON values.
    * "regex" objects must also have "tests": a list of {"input": "text", "match": true or false} cases. A regex must match the entire input.
    * "json" objects have no "tests".
    * Include at least 4 tests per python or regex object, with both passing and failing inputs.
    * Tests must follow directly from the task wording. Do not test behavior the task does not state.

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

    # ensure every entry has a task and a valid format
    if not entries_are_valid(dataset):
        raise ValueError(f"Dataset entries need a 'task' and a 'format' in {sorted(ALLOWED_FORMATS)}: {dataset}")

    # make directory if it doesn't exist and write the dataset
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, 'w') as f:
        json.dump(dataset, f, indent=4)

    return print(f"Dataset generated and saved to {path}\n")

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

    # python solutions are called by name when tested, so tell the model what to call it
    function_hint = f'The function must be named {test_case["function"]}.' if test_case.get("function") else ""

    prompt = f"""

    Please solve the following task:

    {test_case["task"]}

    Respond with only {test_case["format"]} and nothing else. Do not add explanation or commentary.
    {function_hint}
    
    """

    # invoke the client (use prompt if user_message is None)
    return invoke_client(client, api_name, prompt if user_message is None else user_message)    

# method to run test case
def run_test_case(client: Anthropic, api_name: str, test_case: dict | None = None, user_message: str | None = None):

    """Calls run_prompt, then grades the result"""
    output = run_static_prompt(client, api_name, test_case, user_message)

    # strip markdown fences so formatting does not skew syntax checks, tests or the model grade
    clean_output = strip_fences(output)

    # grade the output
    output_graded = grade_output(client, api_name, test_case, clean_output)

    # run the entry's test cases against the solution (None when the entry has none)
    test_run = run_tests(clean_output, test_case)

    return {
        "output": output,
        "test_case": test_case,
        "score": int(output_graded["score"]),
        "strengths": output_graded["strengths"],
        "weaknesses": output_graded["weaknesses"],
        "reasoning": output_graded["reasoning"],
        "syntax_score": grade_syntax(clean_output, test_case),
        "test_score": test_run["score"] if test_run else None,
        "tests_passed": test_run["passed"] if test_run else None,
        "tests_total": test_run["total"] if test_run else None,
        "test_details": test_run["details"] if test_run else None,
        "test_error": test_run["error"] if test_run else None,
    }

# method to leverage model for grading
def grade_output(client: Anthropic, api_name: str, test_case: dict | None = None, output: str | None = None):
    
     # Create evaluation prompt
    eval_prompt = f"""
        You are an expert reviewer of {test_case["format"]}. Evaluate this AI-generated solution.
        
        Task: {test_case["task"]}
        Required format: {test_case["format"]} only, with no explanation or commentary
        Solution: {output}

        Check that the solution is correct and that it is written only in the required format.
        
        Provide your evaluation as a structured JSON object with:
        - "strengths": An array of 1-3 key strengths
        - "weaknesses": An array of 1-3 key areas for improvement  
        - "reasoning": A concise explanation of your assessment
        - "score": A number between 1-10
        
        Guidelines:
        - Respond only with Python, JSON, or a plain Regex
        - Do not add any comments or commentary or explanation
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
            result = {"output": None, "test_case": test_case, "score": None, "syntax_score": None, "test_score": None}
        results.append(result)

    # define the average score over graded cases
    scores = [r["score"] for r in results if r["score"] is not None]
    average_score_task = sum(scores) / len(scores) if scores else None

    # define the average syntax score over graded cases
    syntax_scores = [r["syntax_score"] for r in results if r["syntax_score"] is not None]
    average_syntax_score = sum(syntax_scores) / len(syntax_scores) if syntax_scores else None

    # weight average task and syntax scores (None when nothing was graded)
    average_score = (average_score_task + average_syntax_score) / 2 if scores and syntax_scores else None

    # print the weighted average score
    print(f"\nWeighted average score: {average_score} ({len(scores)}/{len(results)} cases graded)")

    # average the functional test scores separately; only python and regex cases have tests
    test_scores = [r["test_score"] for r in results if r.get("test_score") is not None]
    if test_scores:
        print(f"Test case score: {sum(test_scores) / len(test_scores):.1f} ({len(test_scores)} cases with tests)")

    # return the results
    return results

# method to validate JSON
def validate_json(text):
    try:
        json.loads(text.strip())
        return 10
    except json.JSONDecodeError:
        return 0

# method to validate Python
def validate_python(text):
    try:
        ast.parse(text.strip())
        return 10
    except SyntaxError:
        return 0

# method to validate Regex
def validate_regex(text):
    try:
        re.compile(text.strip())
        return 10
    except re.error:
        return 0

# method to grade the syntax of the output
def grade_syntax(output, test_case):
    """Grades the syntax of the output"""
    if test_case["format"] == "json":
        return validate_json(output)
    if test_case["format"] == "python":
        return validate_python(output)
    return validate_regex(output)

# method to remove markdown code fences (or wrapping backticks) around a model reply
def strip_fences(text: str | None) -> str:
    if not text:
        return ""
    text = text.strip()

    # a fenced block: drop the opening fence line (with optional language) and the closing fence
    fenced = re.fullmatch(r"```[^\n`]*\n(.*?)\n?```", text, flags=re.DOTALL)
    if fenced:
        return fenced.group(1).strip()

    # a single-line value wrapped in backticks, e.g. a regex
    inline = re.fullmatch(r"`([^`\n]+)`", text)
    if inline:
        return inline.group(1).strip()

    return text

# script run in a separate process: loads a solution and checks it against the test cases
TEST_HARNESS = r"""
import contextlib, io, json, re, sys

payload = json.load(sys.stdin)
results = []

if payload["format"] == "python":
    namespace = {"__name__": "solution"}
    # silence anything the solution prints so only the results reach stdout
    with contextlib.redirect_stdout(io.StringIO()):
        exec(compile(payload["code"], "<solution>", "exec"), namespace)
    function = namespace[payload["function"]]
    for test in payload["tests"]:
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                got = function(*test["args"])
            results.append({"ok": got == test["expected"], "got": repr(got)})
        except Exception as e:
            results.append({"ok": False, "got": type(e).__name__ + ": " + str(e)})
else:
    pattern = re.compile(payload["code"])
    for test in payload["tests"]:
        matched = pattern.fullmatch(test["input"]) is not None
        results.append({"ok": matched == test["match"], "got": matched})

print(json.dumps(results))
"""

# method to run an entry's test cases against a solution
def run_tests(code: str, test_case: dict):
    """Returns None if the entry has no tests, else {"score", "passed", "total", "details", "error"}"""
    tests = test_case.get("tests")
    if test_case["format"] not in ("python", "regex") or not tests:
        return None

    payload = {
        "format": test_case["format"],
        "code": code,
        "function": test_case.get("function"),
        "tests": tests,
    }

    def failed(error: str):
        return {"score": 0.0, "passed": 0, "total": len(tests), "details": [], "error": error}

    # run in a separate isolated interpreter in a scratch directory with a timeout
    # (this limits runaway code but is not a security sandbox)
    with tempfile.TemporaryDirectory() as scratch:
        try:
            proc = subprocess.run(
                [sys.executable, "-I", "-c", TEST_HARNESS],
                input=json.dumps(payload), capture_output=True, text=True,
                timeout=TEST_TIMEOUT_SECONDS, cwd=scratch, env={},
            )
        except subprocess.TimeoutExpired:
            return failed(f"timed out after {TEST_TIMEOUT_SECONDS}s")

    if proc.returncode != 0:
        lines = proc.stderr.strip().splitlines()
        return failed(lines[-1] if lines else "solution failed to load")

    try:
        outcomes = json.loads(proc.stdout.strip().splitlines()[-1])
    except (json.JSONDecodeError, IndexError):
        return failed("could not read test results")

    passed = sum(1 for o in outcomes if o["ok"])
    details = [{"test": t, "ok": o["ok"], "got": o["got"]} for t, o in zip(tests, outcomes)]
    return {"score": round(10 * passed / len(tests), 1), "passed": passed, "total": len(tests),
            "details": details, "error": None}
