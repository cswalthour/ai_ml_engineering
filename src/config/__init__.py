# libraries supporting env setup
import yaml
import os
from dotenv import load_dotenv

# load environment variables
load_dotenv()

# method to load config from api_config.yml file
def load_api_config(api_config_path: str, api_name: str):
    
    # load api elements from config file
    with open(api_config_path, 'r') as file:
        api_config = yaml.safe_load(file)

    # api_config.yml holds a list of api entries under "api_config"; find the matching name
    for api_dict in api_config["api_config"]:
        if api_dict["name"] == api_name:
            return api_dict
    raise KeyError(f"api '{api_name}' not found in {api_config_path}")

# method to load a top-level section from any yml file in this folder
def load_config_section(config_path: str, section: str):

    # load yml file and return the requested top-level section
    with open(config_path, 'r') as file:
        return yaml.safe_load(file)[section]

# method to yield api key from environment variable
def get_api(api_config_path: str, api_name: str):

    # load api elements from config file
    api_dict = load_api_config(api_config_path, api_name)

    # extract api key name from api dict and load environment variable
    api_key = os.getenv(api_dict["key"])
    
    # return all api settings (model, max_tokens, etc.) with key replaced by the resolved value
    return {**api_dict, 'key': api_key}

# method to load persona templates from persona.yml file
def load_persona_templates(persona_config_path: str, persona_name: str):
    
    # load persona templates from persona.yml file
    with open(persona_config_path, 'r') as file:
        persona_templates = yaml.safe_load(file)

    # return persona template for the given persona name
    return persona_templates["persona_templates"][persona_name]
