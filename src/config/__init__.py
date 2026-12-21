import yaml
import os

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

# method to yield api key from environment variable
def get_api_key(api_config_path: str, api_name: str):

    # load api elements from config file
    api_dict = load_api_config(api_config_path, api_name)

    # extract api key name from api dict and load environment variable
    api_key = os.getenv(api_dict["key"])
    
    # return api key
    return api_key

