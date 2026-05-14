import sys
import importlib.util
import os


def load_config(args):
    """
    Load and return a config module from the file path passed as a command-line argument.

    Expects the config file path as the second argument (args[1]).
    Exits the program with an error message if:
      - No path is provided
      - The file does not exist

    Args:
        args: Command-line arguments list (typically sys.argv).

    Returns:
        The imported config module with all config variables accessible as attributes.
    """
    if len(args) < 2:
        print("Error: Config file path is required.\nUsage: python main.py <config.py>")
        sys.exit(1)

    config_path = args[1]

    if not os.path.isfile(config_path):
        print(f"Error: Config file not found: {config_path}")
        sys.exit(1)

    spec   = importlib.util.spec_from_file_location("config", config_path)
    config = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(config)
    return config
