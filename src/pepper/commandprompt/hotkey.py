"""
    System wide hotkey using RegisterHotKey (no keyboard hook)

    The hotkey is registered on a dedicated thread which runs its own message loop. When the hotkey is
    pressed, the callback receives the window which was in the foreground at that moment, i.e. the window
    the user wants to act on. The callback is called on the hotkey thread, so it should only hand over
    the work (e.g. put it in a queue).
"""
# Standard Imports
import ctypes
from ctypes import wintypes
from dataclasses import dataclass
import logging
import threading
from typing import Callable

# Third Party Imports
import win32api
import win32con

# Internal Imports


logger = logging.getLogger("HOTKEY")
user32 = ctypes.windll.user32

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

HOTKEY_ID = 1


@dataclass(frozen=True)
class Hotkey:
    vk: int
    modifiers: int = 0
    text: str = ""


_MODIFIERS = {"ctrl": MOD_CONTROL, "control": MOD_CONTROL, "alt": MOD_ALT, "shift": MOD_SHIFT, "win": MOD_WIN}
_KEYS = {
    "space": win32con.VK_SPACE,
    "pause": win32con.VK_PAUSE,
    "insert": win32con.VK_INSERT,
    "apps": win32con.VK_APPS,
}


def parseHotkey(text: str) -> Hotkey:
    """Parse hotkeys like 'f13', 'ctrl+alt+space' or 'win+shift+p'"""
    *modifierNames, keyName = [part.strip().lower() for part in text.split("+")]
    modifiers = 0
    for name in modifierNames:
        if name not in _MODIFIERS:
            raise ValueError(f"Unknown modifier '{name}' in hotkey '{text}'")
        modifiers |= _MODIFIERS[name]

    if keyName in _KEYS:
        vk = _KEYS[keyName]
    elif keyName.startswith("f") and keyName[1:].isdigit() and 1 <= int(keyName[1:]) <= 24:
        vk = win32con.VK_F1 + int(keyName[1:]) - 1
    elif len(keyName) == 1 and keyName.isalnum():
        vk = ord(keyName.upper())
    else:
        raise ValueError(f"Unknown key '{keyName}' in hotkey '{text}'")
    return Hotkey(vk=vk, modifiers=modifiers, text=text)


class HotkeyListener(threading.Thread):
    def __init__(self, hotkey: Hotkey, callback: Callable[[int], None]):
        super().__init__(name="hotkey", daemon=True)
        self.hotkey = hotkey
        self.callback = callback
        self.registered = False
        self.__ready = threading.Event()
        self.__threadId = 0

    def run(self):
        self.__threadId = win32api.GetCurrentThreadId()
        self.registered = bool(
            user32.RegisterHotKey(None, HOTKEY_ID, self.hotkey.modifiers | MOD_NOREPEAT, self.hotkey.vk)
        )
        self.__ready.set()
        if not self.registered:
            logger.error(f"Could not register the hotkey '{self.hotkey.text}', is it used by another application?")
            return

        logger.debug(f"Hotkey '{self.hotkey.text}' registered")
        msg = wintypes.MSG()
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == win32con.WM_HOTKEY and msg.wParam == HOTKEY_ID:
                    target = user32.GetForegroundWindow()
                    try:
                        self.callback(target)
                    except Exception:
                        logger.exception("Hotkey callback failed")
        finally:
            user32.UnregisterHotKey(None, HOTKEY_ID)
            logger.debug("Hotkey unregistered")

    def startAndWait(self, timeout: float = 2.0) -> bool:
        """Start the thread and return True once the hotkey is registered"""
        self.start()
        self.__ready.wait(timeout)
        return self.registered

    def stop(self):
        if self.__threadId:
            user32.PostThreadMessageW(self.__threadId, win32con.WM_QUIT, 0, 0)


if __name__ == "__main__":
    pass
