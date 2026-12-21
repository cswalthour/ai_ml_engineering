# libraries supporting env setup
from argparse import OPTIONAL
import os
from anthropic import Anthropic

# load custom modules
from pathlib import Path
from config import load_config_section, get_api

# define path to api config
API_CONFIG_PATH = str(Path(__file__).resolve().parents[1] / "config" / "api_config.yml")

# define structured data config path
STRUCTURED_DATA_CONFIG_PATH = str(Path(__file__).resolve().parents[1] / "config" / "str_data.yml")

# import custom modules
from utils.claude_skills.str_data import (detect_persona, build_system_parameter,\
    detect_temperature, detect_stop_seq)

# conversation history by api name, kept for the life of the process
CONVERSATIONS: dict[str, list] = {}

# method for user add message to the conversation
def add_message(conversation, message):
    conversation.append({"role": "user", "content": message})
    return conversation

# method for assistant add message to the conversation
def add_assistant_message(conversation, message, \
    prefill: list[str] | None = None):

    # if prefill is true, then add the message to the conversation as a prefilled message
    if prefill:
        # add prefilled message to the conversation
        conversation.append({"role": "assistant", "content": prefill})

        # add regular message to the conversation
        conversation.append({"role": "user", "content": message})
        
    else:
        conversation.append({"role": "assistant", "content": message})

    return conversation

# method to execute the conversation
def claude_execute(client:Anthropic, api_name: str, user_message:str, prefill: list[str] | None = None):

    # load api config
    api_config = get_api(API_CONFIG_PATH, api_name)
    
    # load api config to review
    str_data_elements = load_config_section(STRUCTURED_DATA_CONFIG_PATH, "structured_data_types")

    # conversation history persists across calls for the same api
    conversation = CONVERSATIONS.setdefault(api_name, [])

    # define additional params to be added to client params
    additional_params = {}

    # message text with any detected instructions (temperature, persona, stop seq) stripped out
    cleaned_message = user_message

    # iterate through structured data elements
    for element in str_data_elements:

        # check if temperature is detected
        if element == "temperature":
            temp_detect = detect_temperature(cleaned_message)
            if temp_detect["has_temperature"]:
                cleaned_message = temp_detect["cleaned_message"]
                additional_params["temperature"] = temp_detect["temperature"]

        # check if persona is detected
        if element == "persona":
            persona_detect = detect_persona(cleaned_message)
            if persona_detect["has_persona"]:
                cleaned_message = persona_detect["cleaned_message"]

        # check if stop sequence is detected
        if element == "stop_sequence":
            stop_detect = detect_stop_seq(cleaned_message)
            if stop_detect["has_stop_seq"]:
                cleaned_message = stop_detect["cleaned_message"]
                additional_params["stop_sequences"] = stop_detect["stop_sequences"]

    # add cleaned user message to the conversation
    add_message(conversation, cleaned_message)

    # build system parameter from the persona (if any)
    system_parameter = build_system_parameter(detect_persona(user_message))

    # check if system parameter is not empty
    if system_parameter:

        # extract system prompt text from system parameter
        additional_params["system"] = system_parameter[0]["text"]

    # stream the response with the claude client and parmas 
    # parmas include model, max_tokens, and conversation history
    # messages include cleaned user message and system parameter (if any)
    with client.messages.stream(**additional_params, model=api_config["model"],
        max_tokens=api_config["max_tokens"], messages=conversation) as stream:
        # stream the response
        for text in stream.text_stream:
            print(text, end="", flush=True)

        # collect the complete response once streaming has finished
        final_message = stream.get_final_message()

    print()

    # append the assistant's reply so the next turn has the full history
    response_text = "".join(block.text for block in final_message.content if block.type == "text")
    if response_text:
        add_assistant_message(conversation, response_text)

    # return conversation
    return conversation

# method to generate datasets
def generate_dataset(client: Anthropic, model: str, prompt: str = None):

    # import json
    import json
    from pathlib import Path

    # default prompt
    prompt = '''

        Generate a evaluation dataset for a prompt evaluation. The dataset will be used to evaluate prompts
        that generate Python, JSON, or Regex specifically for AWS-related tasks. Generate an array of JSON objects,
        each representing task that requires Python, JSON, or a Regex to complete.

        Example output:
        ```json
        [
            {
                "task": "Description of task",
            },
            ...additional
        ]
        ```

        * Focus on tasks that can be solved by writing a single Python function, a single JSON object, or a regular expression.
        * Focus on tasks that do not require writing much code

        Please generate 3 objects.

    '''

    # one-off request, kept separate from the interactive conversation history
    response = client.messages.create(
        model=model,
        max_tokens=1024,
        messages=[{"role": "user", "content": prompt}],
    )

    # extract assistant response text
    response_text = response.content[0].text

    # strip markdown code fences if present
    response_text = response_text.strip()
    if response_text.startswith("```"):
        response_text = response_text.split("\n", 1)[-1]
    if response_text.endswith("```"):
        response_text = response_text.rsplit("```", 1)[0]

    # convert response to json
    conversation = json.loads(response_text)

    # resolve folder path to root directory
    output_dir = Path(__file__).resolve().parent.parent.parent / "datasets"
    output_file = output_dir / "dataset.json"

    # create output directory if it doesn't exist
    output_dir.mkdir(parents=True, exist_ok=True)

    # save json file to local directory
    with open(output_file, "w") as f:
        json.dump(conversation, f, indent=4)

    # return printed location of output file
    return f"Dataset saved to {output_file}\n"