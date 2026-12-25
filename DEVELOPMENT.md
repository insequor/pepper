# Notes on Development

## Application Structure

Pepper runs as a single process (`pepper.app`):

* **Hotkey thread** (`commandprompt/hotkey.py`): registers the hotkey with `RegisterHotKey` and runs a message
  loop. On activation it hands the window that was in the foreground to the UI thread through a queue.
* **UI thread** (main): the tkinter prompt window (`commandprompt/prompt.py`) and the controller state machine
  (`commandprompt/controller.py`). The prompt takes the focus while it is open, so it receives the keys itself.
  When it closes, the focus goes back to the previous window and then the command runs.
* **Commands** (`commands/`) are plugin modules loaded by `commandprompt/commander.py`. App specific wrappers
  live in `applications/`.

See `docs/architecture-review.md` for the review this structure comes from, and `bd list` for the planned work.
