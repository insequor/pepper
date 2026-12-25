"""
    Settings for the "agents" command

    Each agent is an option of the "agents" command. Choosing it opens a new terminal window in the agent's
    folder and starts the agent CLI there:

        "agents": {
            "librarian": {
                "folder": r"D:\\Notes",                 # working folder (required)
                "args": ["--model", "opus"],          # extra CLI arguments (optional)
                "title": "Librarian",                 # window title (optional, defaults to the name)
            },
        }

    Put your own agents in agents_settings_local.py next to this file (not committed, see .gitignore),
    defining a Settings dict in the same format. Its "agents" are added to the ones below, other keys
    replace the defaults. The settings are read each time the agents are listed, no restart needed.
"""
# Standard Imports
import importlib.util
from pathlib import Path


DEFAULTS = {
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


def loadSettings() -> dict:
    """Defaults merged with agents_settings_local.py, read from disk on each call"""
    local = _loadLocalSettings()
    settings = {**DEFAULTS, **{key: value for key, value in local.items() if key != "agents"}}
    settings["agents"] = {**DEFAULTS["agents"], **local.get("agents", {})}
    return settings
