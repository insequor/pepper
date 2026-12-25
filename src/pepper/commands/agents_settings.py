"""
    Settings for the agents/<name> commands

    Each agent becomes a command "agents/<name>" which opens a new terminal window in the agent's folder
    and starts the agent CLI there:

        "agents": {
            "librarian": {
                "folder": r"D:\\Notes",                 # working folder (required)
                "args": ["--model", "opus"],          # extra CLI arguments (optional)
                "title": "Librarian",                 # window title (optional, defaults to the name)
            },
        }

    Put your own agents in agents_settings_local.py next to this file (not committed, see .gitignore),
    defining a Settings dict in the same format. Its "agents" are added to the ones below, other keys
    replace the defaults.
"""
# Standard Imports
import importlib.util
from pathlib import Path


Settings = {
    "agents": {},
    # Agent CLI, the agent's "args" are appended
    "command": ["claude"],
    # Terminal to open: "wt" (Windows Terminal) or None for a plain console window.
    # window: "new" opens a new Windows Terminal window, "last" a new tab in the most recent window
    "terminal": {"program": "wt", "window": "new"},
}


def _loadLocalSettings() -> dict:
    path = Path(__file__).with_name("agents_settings_local.py")
    if not path.is_file():
        return {}
    spec = importlib.util.spec_from_file_location("pepper_agents_settings_local", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return getattr(module, "Settings", {})


_local = _loadLocalSettings()
Settings["agents"].update(_local.get("agents", {}))
Settings.update({key: value for key, value in _local.items() if key != "agents"})
