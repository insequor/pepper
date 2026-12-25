"""
    Pepper entry point: a single process

    * Hotkey thread: RegisterHotKey message loop, hands activations over through a queue
    * UI thread (main): tkinter prompt window and the controller; commands run here as well for now
"""
# Standard Imports
import logging
import queue
import signal
import ctypes
import sys
import tkinter as tk

# Third Party Imports

# Internal Imports
from pepper import settings
from pepper.commandprompt.commander import manager
from pepper.commandprompt.controller import Controller
from pepper.commandprompt.hotkey import HotkeyListener, parseHotkey
from pepper.commandprompt.prompt import PromptWindow


# How often the UI thread checks for hotkey activations (and lets Python handle Ctrl+C)
POLL_INTERVAL_MS = 15


def main() -> int:
    logging.basicConfig(level=settings.LOGLEVEL)
    logger = logging.getLogger("PEPPER")
    logger.info("START")

    hotkey = parseHotkey(settings.HOTKEY)
    activations: queue.SimpleQueue[int] = queue.SimpleQueue()
    listener = HotkeyListener(hotkey, activations.put)

    # Creating the Tk window activates it, even if it is hidden right away; give the foreground back afterwards
    user32 = ctypes.windll.user32
    previousForeground = user32.GetForegroundWindow()
    root = tk.Tk()
    prompt = PromptWindow(root)
    root.update_idletasks()
    if previousForeground:
        user32.SetForegroundWindow(previousForeground)
    controller = Controller(prompt, activationKey=hotkey.vk)
    prompt.controller = controller

    def onMessage(msg: str, data):
        match msg:
            case "exit":
                logger.debug("exit requested")
                root.after(0, root.quit)
            case _:
                logger.warning(f"Unknown message: {msg}")

    manager.messageHandler = onMessage

    if not listener.startAndWait():
        root.destroy()
        return 1

    def poll():
        try:
            while True:
                target = activations.get_nowait()
                # Our own (hidden) window can be the foreground one, e.g. right after start up
                controller.activate(None if target == prompt.hwnd else target)
        except queue.Empty:
            pass
        root.after(POLL_INTERVAL_MS, poll)

    poll()
    signal.signal(signal.SIGINT, lambda *_: root.quit())
    logger.info(f"Ready, press '{hotkey.text}' to open the command prompt")
    try:
        root.mainloop()
    finally:
        listener.stop()
        listener.join(timeout=2)
        root.destroy()
    logger.info("END")
    return 0


if __name__ == "__main__":
    sys.exit(main())
