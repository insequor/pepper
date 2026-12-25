"""
    agents: start an agent (Claude Code by default) in a predefined folder

    The configured agents are the options of the command: type "agents", choose one (e.g. "librarian").
    Opens a new terminal window in the agent's folder and starts the agent CLI with the agent's arguments.
    The CLI runs inside "cmd /k", so the window stays open at a prompt in that folder when the agent exits.
    Agents are defined in agents_settings.py / agents_settings_local.py.
"""
# Standard Imports
from dataclasses import dataclass
import logging
from pathlib import Path
import shutil
import subprocess

# Third Party Imports

# Internal Imports
from pepper.commands.agents_settings import loadSettings


NAME = "agents"

logger = logging.getLogger("AGENTS")


@dataclass
class Launch:
    args: list[str]
    cwd: str
    newConsole: bool  # start in a new console window (plain console), Windows Terminal opens its own


def buildLaunch(name: str, agent: dict, settings: dict, terminalPath: str | None) -> Launch:
    """
        Command line to start the agent. terminalPath is the resolved Windows Terminal executable, or None
        for a plain console window
    """
    if "folder" not in agent:
        raise ValueError(f"Agent '{name}' has no folder")
    folder = Path(agent["folder"]).expanduser()
    if not folder.is_dir():
        raise ValueError(f"Folder of agent '{name}' does not exist: {folder}")

    cli = [*settings["command"], *agent.get("args", [])]
    if terminalPath:
        # Windows Terminal treats ';' as a separator between its own commands
        cli = [arg.replace(";", r"\;") for arg in cli]
        window = settings.get("terminal", {}).get("window", "new")
        title = agent.get("title", name)
        args = [terminalPath, "-w", window, "new-tab", "-d", str(folder), "--title", title, "cmd", "/k", *cli]
        return Launch(args=args, cwd=str(folder), newConsole=False)
    return Launch(args=["cmd", "/k", *cli], cwd=str(folder), newConsole=True)


def resolveTerminal(settings: dict) -> str | None:
    program = (settings.get("terminal") or {}).get("program")
    if not program:
        return None
    path = shutil.which(program)
    if path is None:
        logger.warning(f"Terminal '{program}' not found, using a plain console window")
    return path


class Command:
    author = 'Ozgur Aydin Yuksel'
    info = '''Start an agent CLI in a predefined folder, in a new terminal window'''

    def __init__(self, ui, wx, manager):
        self.manager = manager
        self.names = [NAME]

    @property
    def options(self) -> list[str]:
        """The configured agents, read from the settings each time so edits apply without a restart"""
        return sorted(loadSettings()["agents"])

    def execute(self, name, option):
        settings = loadSettings()
        agentName = option.strip()
        if agentName not in settings["agents"]:
            logger.warning(f"Unknown agent '{agentName}', configure it in agents_settings_local.py")
            return False
        agent = settings["agents"][agentName]
        launch = buildLaunch(agentName, agent, settings, resolveTerminal(settings))
        logger.debug(f"Starting agent '{agentName}': {launch.args} in {launch.cwd}")
        subprocess.Popen(
            launch.args,
            cwd=launch.cwd,
            creationflags=subprocess.CREATE_NEW_CONSOLE if launch.newConsole else 0,
        )
        return True


if __name__ == '__main__':
    pass
