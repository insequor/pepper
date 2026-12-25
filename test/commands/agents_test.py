# Standard Imports
from pathlib import Path
import tempfile

# Third Party Imports

# Internal Imports
from expect import expect, test_that, run
from pepper.commands import agents


FOLDER = tempfile.gettempdir()
SETTINGS = {"command": ["claude"], "terminal": {"program": "wt", "window": "new"}}


class AgentsTestCase:

    @test_that("With Windows Terminal, the agent starts in a new window in its folder, inside cmd /k")
    def _(_):
        launch = agents.buildLaunch("librarian", {"folder": FOLDER, "args": ["--model", "opus"]}, SETTINGS, "wt.exe")
        expect(launch.args) == ["wt.exe", "-w", "new", "new-tab", "-d", FOLDER, "--title", "librarian",
                                "cmd", "/k", "claude", "--model", "opus"]
        expect(launch.newConsole) == False

    @test_that("The title setting is used as the window title")
    def _(_):
        launch = agents.buildLaunch("librarian", {"folder": FOLDER, "title": "Librarian"}, SETTINGS, "wt.exe")
        expect(launch.args[launch.args.index("--title") + 1]) == "Librarian"

    @test_that("Semicolons are escaped for Windows Terminal")
    def _(_):
        launch = agents.buildLaunch("x", {"folder": FOLDER, "args": ["a;b"]}, SETTINGS, "wt.exe")
        expect(launch.args[-1]) == r"a\;b"

    @test_that("Without Windows Terminal, a plain console window is used")
    def _(_):
        launch = agents.buildLaunch("x", {"folder": FOLDER}, SETTINGS, None)
        expect(launch.args) == ["cmd", "/k", "claude"]
        expect(launch.cwd) == str(Path(FOLDER))
        expect(launch.newConsole) == True

    @test_that("A missing folder is reported")
    def _(_):
        try:
            agents.buildLaunch("x", {"folder": str(Path(FOLDER) / "does-not-exist-pepper")}, SETTINGS, None)
            raised = False
        except ValueError:
            raised = True
        expect(raised) == True

    @test_that("There is a single 'agents' command, the configured agents are its options")
    def _(_):
        original = agents.loadSettings
        try:
            agents.loadSettings = lambda: {**SETTINGS, "agents": {"librarian": {"folder": FOLDER}, "coder": {"folder": FOLDER}}}
            command = agents.Command(None, None, None)
            expect(command.names) == ["agents"]
            expect(command.options) == ["coder", "librarian"]
        finally:
            agents.loadSettings = original

    @test_that("Without configured agents the command is still there, with no options")
    def _(_):
        original = agents.loadSettings
        try:
            agents.loadSettings = lambda: {**SETTINGS, "agents": {}}
            command = agents.Command(None, None, None)
            expect(command.names) == ["agents"]
            expect(command.options) == []
            expect(command.execute("agents", "librarian")) == False
        finally:
            agents.loadSettings = original

if __name__ == "__main__":
    run()
