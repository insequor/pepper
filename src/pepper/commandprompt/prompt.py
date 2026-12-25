"""
    Prompt window (tkinter)

    A borderless, topmost window which takes the focus while the controller is active, so the keys go to
    us instead of the target window, no keyboard hook needed. Key events are forwarded to the controller,
    controller notifications update the widgets (one render per key, no page reloads).
"""
# Standard Imports
import ctypes
import logging
import tkinter as tk
import tkinter.font as tkfont

# Third Party Imports
import win32con
import win32gui

# Internal Imports
from .controller import Controller, ControllerHandler, KeyboardEvent, KeyInfo


logger = logging.getLogger("PROMPT")
user32 = ctypes.windll.user32

GA_ROOT = 2
TK_LOCK_MASK = 0x0002   # CapsLock bit of tk.Event.state

BACKGROUND = "#1e1e2e"
FOREGROUND = "#cdd6f4"
DIMMED = "#7f849c"
MATCH = "#89b4fa"
SELECTED_BACKGROUND = "#313244"
SELECTED_FOREGROUND = "#a6e3a1"


class PromptWindow(ControllerHandler):
    VISIBLE_ITEMS = 9
    WIDTH = 640

    def __init__(self, root: tk.Tk):
        self.root = root
        self.controller: Controller | None = None

        self.__title = ""
        self.__entry = ""
        self.__options: list[str] = []
        self.__selected = -1
        self.__start = 0
        self.__renderPending = False

        root.withdraw()
        root.title("Pepper")
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        root.configure(bg=BACKGROUND, highlightthickness=1, highlightbackground=DIMMED)

        family = "Segoe UI"
        titleFont = tkfont.Font(family=family, size=11)
        entryFont = tkfont.Font(family=family, size=22)
        listFont = tkfont.Font(family=family, size=13)

        self.titleLabel = tk.Label(root, anchor="w", bg=BACKGROUND, fg=DIMMED, font=titleFont)
        self.titleLabel.pack(fill="x", padx=16, pady=(12, 0))
        self.entryLabel = tk.Label(root, anchor="w", bg=BACKGROUND, fg=FOREGROUND, font=entryFont)
        self.entryLabel.pack(fill="x", padx=16)
        self.list = tk.Text(
            root, height=self.VISIBLE_ITEMS + 1, bg=BACKGROUND, fg=FOREGROUND, font=listFont, bd=0,
            highlightthickness=0, cursor="arrow", wrap="none", padx=16, pady=4,
        )
        self.list.pack(fill="both", padx=0, pady=(4, 12))
        self.list.tag_configure("match", foreground=MATCH)
        self.list.tag_configure("selected", background=SELECTED_BACKGROUND, foreground=SELECTED_FOREGROUND)
        self.list.tag_configure("more", foreground=DIMMED)
        self.list.configure(state="disabled")

        root.bind("<KeyPress>", self.__onKeyPress)
        root.bind("<KeyRelease>", self.__onKeyRelease)

    #
    # Window handling
    #
    @property
    def hwnd(self) -> int:
        return user32.GetAncestor(self.root.winfo_id(), GA_ROOT)

    def show(self):
        root = self.root
        root.update_idletasks()
        x = (root.winfo_screenwidth() - self.WIDTH) // 2
        y = root.winfo_screenheight() // 4
        root.geometry(f"{self.WIDTH}x{root.winfo_reqheight()}+{x}+{y}")
        root.deiconify()
        root.lift()
        root.attributes("-topmost", True)
        root.update_idletasks()
        try:
            # Allowed since our process received the hotkey, i.e. the last input event
            win32gui.SetForegroundWindow(self.hwnd)
        except Exception:
            logger.warning("Could not bring the prompt to the foreground", exc_info=True)
        root.focus_force()
        # If the activation key was released before we got the focus, its key up went to the other window
        root.after(30, self.__checkActivationKeyReleased)

    def hide(self):
        self.root.withdraw()

    def __checkActivationKeyReleased(self):
        if self.controller and self.controller.active and not (user32.GetAsyncKeyState(KeyInfo.activation) & 0x8000):
            self.controller.activationKeyReleased()

    #
    # Key events
    #
    def __onKeyPress(self, event: tk.Event):
        if self.controller:
            self.controller.keyDown(KeyboardEvent(KeyID=event.keycode, Ascii=self.__char(event)))
        return "break"

    def __onKeyRelease(self, event: tk.Event):
        if self.controller:
            self.controller.keyUp(KeyboardEvent(KeyID=event.keycode, Ascii=self.__char(event)))
        return "break"

    @staticmethod
    def __char(event: tk.Event) -> str:
        """
            When CapsLock is the hotkey, pressing it also switches caps on (RegisterHotKey can't prevent that,
            it is switched back off when the prompt closes). Undo its effect on the letters typed meanwhile
        """
        char = event.char
        capsOn = bool(int(event.state) & TK_LOCK_MASK)
        if KeyInfo.activation == win32con.VK_CAPITAL and capsOn and char.isalpha():
            char = char.swapcase()
        return char

    #
    # ControllerHandler
    #
    def onControllerMessage(self, msg):
        match msg:
            case ControllerHandler.activated:
                self.__render()
                if self.root.state() == "withdrawn":
                    self.show()
            case ControllerHandler.deactivated:
                self.hide()

    def onTitleChanged(self, title: str):
        self.__title = title
        self.__entry = ""
        self.__scheduleRender()

    def onTextChanged(self, text, lastEntry):
        self.__entry = text
        self.__scheduleRender()

    def onOptionsChanged(self, options):
        self.__options = list(options)
        self.__start = 0
        self.__scheduleRender()

    def onOptionSelectionChanged(self, options, selection):
        self.__selected = selection
        self.__scheduleRender()

    #
    # Rendering
    #
    def __scheduleRender(self):
        # Several notifications arrive for a single key press, render once
        if not self.__renderPending:
            self.__renderPending = True
            self.root.after_idle(self.__render)

    def __render(self):
        self.__renderPending = False
        self.titleLabel.configure(text=self.__title)
        self.entryLabel.configure(text=self.__entry or " ")

        count = self.VISIBLE_ITEMS
        if self.__selected >= 0:
            if self.__selected < self.__start:
                self.__start = self.__selected
            elif self.__selected >= self.__start + count:
                self.__start = self.__selected - count + 1
        start = self.__start
        end = min(start + count, len(self.__options))

        text = self.list
        text.configure(state="normal")
        text.delete("1.0", "end")
        needle = self.__entry.lower()
        for idx in range(start, end):
            item = self.__options[idx]
            lineStart = text.index("end-1c")
            text.insert("end", item + "\n")
            pos = item.lower().find(needle) if needle else -1
            if pos >= 0:
                text.tag_add("match", f"{lineStart}+{pos}c", f"{lineStart}+{pos + len(needle)}c")
            if idx == self.__selected:
                text.tag_add("selected", lineStart, f"{lineStart} lineend+1c")
        if end < len(self.__options):
            text.insert("end", "...", "more")
        text.configure(state="disabled")


if __name__ == "__main__":
    pass
