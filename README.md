# pepper

NOTE: This is a side project and not ready to use. I am playing with it whenever I find some time..


This project is heavily influenced by Enso from Humanized. Actually it started as a copy of that project just to see what I can do myself with Python. Later on Enso became opensource and I stopped my work on this. Enso clearly provided a more professional implementation. However I stop using it all together for one reason or other.

Recently I needed some way of extended Outlook. Macros didn't work due to company regulations and I didn't want to write plugins for it. I checked where the Enso was. As far as I see community edition is not actively developed anymore. So I dediced to give it another go for my utility.

Pepper replaces the nsqrCommander repo which was the start of this project. Pepper will have a wider focus than just being a Capslock hack (it's just the user interaction method after all). And hopefully it will get a better Readme.

## How to start

Requires [uv](https://docs.astral.sh/uv/) and Windows.

```
uv sync
uv run pepper
```

Press `F13` to open the command prompt. Either hold it while typing and release to execute (quasimodal), or
tap it, type, and press `Enter` (`Esc` cancels). The `exit` command closes the application.

The prompt takes the focus while it is open and gives it back to the previous window before a command runs. No
keyboard hook is used, the hotkey is registered with Windows (`RegisterHotKey`).

Set `PEPPER_HOTKEY` to use another hotkey, e.g. `ctrl+alt+space`.

## Agents

The `agents` command lists your agents as options; choosing one opens a new terminal window (Windows Terminal if available) in a predefined folder and
start Claude Code there with predefined arguments. When the agent exits, the window stays open at a prompt in that
folder. Define your agents in `src/pepper/commands/agents_settings_local.py` (not committed, read each time the
agents are listed, so no restart is needed):

```python
Settings = {
    "agents": {
        "librarian": {"folder": r"D:\Notes", "args": ["--model", "opus"], "title": "Librarian"},
    },
}
```

See `src/pepper/commands/agents_settings.py` for all options.

## Running the tests

```
uv run python test/commandprompt/commander_test.py
uv run python test/commands/agents_test.py
```
