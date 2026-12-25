#=============================================================================
#=== Ozgur Aydin Yuksel, 2007 (c)
#=============================================================================

# Standard Imports
from dataclasses import dataclass
import logging
import time
from typing import Callable

# Third Party Imports
import win32con
import win32gui

# Internal Imports
from pepper import applications
from .commander import COMMANDS_FOLDER, Manager, manager


__doc__ = """
    Controller: the state machine of the command prompt

    Activation comes from the registered hotkey (with the window which was in the foreground at that
    moment), key events come from the prompt window, which has the focus while the controller is active.
    When the controller is deactivated the focus is given back to that window before a command runs.
    Everything runs on the UI thread.

    Interaction:
        * Quasimodal: hold the activation key, type, release the activation key to execute
        * Non-quasimodal: tap the activation key, type, press Enter to execute
        * Esc cancels
"""

logger = logging.getLogger("CONTROLLER")


@dataclass(kw_only=True)
class KeyboardEvent:
    KeyID: int      # Windows virtual key code
    Ascii: str      # Typed character, empty if the key does not produce one


class ControllerHandler:
    # Message identifiers which are sent to controller handlers
    activated = 'activated'
    deactivated = 'deactivated'

    def onControllerMessage(self, iMsg):
        pass

    def onTitleChanged(self, title: str):
        pass

    def onTextChanged(self, iText, iLastEntry):
        """
        Will be called when the current text is changed. Here we can display it
        """
        pass

    def onOptionsChanged(self, iOptions):
        pass

    def onOptionSelectionChanged(self, iOptions, iSelection):
        """
        iOptions: A list of options
        iSelection: Index of currently selected item, might be -1 for no selection
        """
        pass


#
#
#
class BaseState:

    def __init__(self, controller: "Controller"):
        object.__init__(self)
        self.controller = controller
        self.__options = []
        self.__selectedIdx = -1
        self.__entry = ''
        self.title = ''

    @property
    def options(self):
        return self.__options

    @options.setter
    def options(self, options):
        self.__options = options
        try:
            self.controller.handler.onOptionsChanged(self.__options)
        except Exception as error:
            logger.exception(error)

    @property
    def selectedIdx(self):
        return self.__selectedIdx

    @selectedIdx.setter
    def selectedIdx(self, selection):
        try:
            if selection != self.__selectedIdx:
                max = len(self.options)
                if selection < -1:
                    self.__selectedIdx = max - 1
                elif selection >= max:
                    self.__selectedIdx = 0
                else:
                    self.__selectedIdx = selection
            self.controller.handler.onOptionSelectionChanged(self.__options, self.__selectedIdx)
        except Exception as error:
            logger.exception(error)

    @property
    def selectedText(self):
        idx = self.selectedIdx
        if idx >= 0 and idx < len(self.options):
            return self.options[idx]
        else:
            return ''

    @property
    def entry(self):
        return self.__entry

    @entry.setter
    def entry(self, entry):
        try:
            select = -1

            if len(entry) > len(self.__entry):
                oldOptions = self.options
            else:
                oldOptions = self.allOptions()
            self.__entry = entry

            newOptions = []
            for option in oldOptions:
                if self.findFunction(option, entry) >= 0:
                    newOptions.append(option)
            if len(newOptions) > 0:
                select = 0
            self.options = newOptions
            self.selectedIdx = select
            self.controller.handler.onTextChanged(self.__entry, None)
        except Exception as error:
            logger.exception(error)

    @property
    def complatedEntry(self):
        entry = self.selectedText
        if entry == '':
            entry = self.entry
        return entry

    def allOptions(self) -> list[str]:
        """Unfiltered options, used when the entry gets shorter"""
        return []

    def execute(self, key):
        self.controller.execute(self.complatedEntry)

    def cancel(self):
        self.controller.cancel()

    def activate(self, command):
        self.__entry = ''
        self.__options = []
        self.__selectedIdx = -1

    def deactivate(self):
        pass

    def processKeys(self, key):
        try:
            if key.id == KeyInfo.activation:
                pass
            elif key.id == KeyInfo.cancel:
                pass
            elif key.id in KeyInfo.autoComplate:
                pass
            elif key.id in KeyInfo.ignored:
                pass
            elif key.id in KeyInfo.previous:
                self.selectedIdx -= 1
            elif key.id in KeyInfo.next:
                self.selectedIdx += 1
            elif key.id in KeyInfo.back:
                if KeyInfo.hasModifiers():
                    newText = ''
                else:
                    newText = self.entry
                    newPos = len(newText) - 1
                    if newPos >= 0:
                        newText = newText[:newPos]
                self.entry = newText
            elif key.chr and key.chr.isprintable():
                self.entry += key.chr
        except Exception as error:
            logger.exception(error)

    def findFunction(self, option, entry):
        raise NotImplementedError()


#
#
#
class CommandState (BaseState):
    '''
        Command State might be in quasimodal or non-quasimodal. It should handle its own states
        to handle the key evens
    '''
    def __init__ (self, controller):
        super().__init__(controller)
        self.onKeyDown = self.__tKeyDown
        self.onKeyUp = self.__tKeyUp
        self.title = 'Start Typing...'

    def activate(self, command):
        '''
            Will be called when state is activated, both command and option will be empty
            Command state always start in transient mode

            When command state is activated it should get the command names from manager
            and update the options list
        '''
        super().activate(command)
        assert(command == None)
        assert(manager.command == None)

        self.onKeyDown = self.__tKeyDown
        self.onKeyUp = self.__tKeyUp

        try:
            self.options = manager.getOptions()
        except Exception as error:
            logger.exception(error)

    def allOptions(self) -> list[str]:
        return manager.getOptions()

    @property
    def isTransient(self) -> bool:
        return self.onKeyUp == self.__tKeyUp

    def findFunction(self, option, entry):
        return option.find(entry)

    #
    # Internal States to handle key events
    #
    #---Transient State
    #---
    def __tKeyDown(self, key):
        '''
            This is a transient state, if any key down event is received, it should
            switch to Quasimodal state. Auto-repeat of the activation key is ignored
        '''
        if key.id == KeyInfo.activation:
            return
        self.processKeys(key)
        self.onKeyDown = self.__qmKeyDown
        self.onKeyUp = self.__qmKeyUp

    def __tKeyUp(self, key):
        '''
            Since Active state is transient, releasing the activation key switches to Non-quasimodal state
        '''
        if key.id == KeyInfo.activation:
            self.onKeyDown = self.__nqmKeyDown
            self.onKeyUp = self.__nqmKeyUp

    #---Quasimodal State
    #---
    def __qmKeyDown(self, key):
        '''
            This is same with Non-quasimodal state, we simply process the keys
        '''
        self.processKeys(key)

    def __qmKeyUp(self, key):
        '''
            Execute if the activation key is released (or Enter, in case we missed the release),
            cancel on <ESC>
        '''
        if key.id in (KeyInfo.activation, KeyInfo.enter):
            self.execute(key)
        elif key.id == KeyInfo.cancel:
            self.cancel()

    #---Non-Quasimodal State
    #---
    def __nqmKeyDown(self, key):
        '''
            This is same with Quasimodal state, we simply process the keys
        '''
        self.processKeys(key)

    def __nqmKeyUp(self, key):
        '''
            Execute only of <Enter> Up is received, and cancel if <ESC> Up is received
        '''
        if key.id == KeyInfo.enter:
            self.execute(key)
        elif key.id == KeyInfo.cancel:
            self.cancel()


#
#
#
class OptionState (BaseState):
    '''Options State is non-quasimodal. It handles following special key events:
        - <Esc> Up: Deactivates the controller
        - <Enter> Up: Executes the command
    '''

    def activate(self, command):
        '''
            Will be called when state is activated. Command is the current command instance Option is most likely empty
        '''
        BaseState.activate(self, command)
        assert(command)
        name = getattr(command, 'internallyUsedName', 'XXX')
        self.title = name + '...'
        try:
            self.options = list(command.options)
            # Like the command state: the first option is selected until the user types
            self.selectedIdx = 0 if self.options else -1
        except Exception as error:
            logger.exception(error)

    def allOptions(self) -> list[str]:
        return list(getattr(manager.command, "options", None) or [])

    def onKeyDown(self, key):
        self.processKeys(key)

    def onKeyUp(self, key):
        '''
            <Enter> Up: Execute
            <Esc> Up: Deactivate
        '''
        if key.id == KeyInfo.enter:
            self.execute(key)
        elif key.id == KeyInfo.cancel:
            self.cancel()

    def findFunction(self, option, entry):
        return option.lower().find(entry.lower())


#
#
#
class KeyInfo:
    modifiers = {win32con.VK_SHIFT:0,
                 win32con.VK_CONTROL:0,
                 win32con.VK_MENU:0,
                 win32con.VK_LSHIFT:0,
                 win32con.VK_RSHIFT:0,
                 win32con.VK_LMENU:0,
                 win32con.VK_RMENU:0,
                 win32con.VK_LCONTROL:0,
                 win32con.VK_RCONTROL:0}

    autoComplate = [win32con.VK_RIGHT, win32con.VK_TAB, win32con.VK_END]

    previous = [win32con.VK_UP, win32con.VK_PRIOR]

    next = [win32con.VK_DOWN, win32con.VK_NEXT]

    back = [win32con.VK_LEFT, win32con.VK_BACK]

    ignored = [win32con.VK_HOME, win32con.VK_RETURN]

    # The key of the registered hotkey, set by the Controller
    activation = win32con.VK_F13

    cancel = win32con.VK_ESCAPE

    enter = win32con.VK_RETURN

    @classmethod
    def hasModifiers(cls):
        for key in KeyInfo.modifiers:
            if KeyInfo.modifiers[key]:
                return True
        return False

    def __init__(self, evt: KeyboardEvent):
        self.evt = evt
        self.id = evt.KeyID
        self.chr = evt.Ascii


#=============================================================================
#===
#=============================================================================
class Controller:
    # Time given to the target window to process getting the focus back before a command runs
    FOCUS_SETTLE_TIME = 0.05

    def __init__(self, handler: ControllerHandler, activationKey: int = win32con.VK_F13,
                 onDeactivated: Callable[[], None] | None = None):
        KeyInfo.activation = activationKey
        self.handler = handler
        self.onDeactivated = onDeactivated

        self.__commandState = CommandState(self)
        self.__optionState = OptionState(self)
        self.__state: BaseState | None = None

        # The window which was in the foreground when the hotkey was pressed
        self.targetHwnd: int | None = None

        Manager.commandsFolder = COMMANDS_FOLDER
        manager.refresh()

    @property
    def active(self) -> bool:
        return self.__state is not None

    #---
    def keyDown(self, evt: KeyboardEvent):
        key = KeyInfo(evt)
        if key.id in KeyInfo.modifiers:
            KeyInfo.modifiers[key.id] = True
            return
        if self.__state:
            self.__state.onKeyDown(key)

    #---
    def keyUp(self, evt: KeyboardEvent):
        key = KeyInfo(evt)
        if key.id in KeyInfo.modifiers:
            KeyInfo.modifiers[key.id] = False
            return
        if self.__state:
            self.__state.onKeyUp(key)

    #---
    def activationKeyReleased(self):
        """
            Called when the activation key was released before the prompt window got the focus, so its key up
            event went to the other window. Same as receiving it ourselves, if nothing else happened meanwhile
        """
        if self.__state is self.__commandState and self.__commandState.isTransient:
            self.__state.onKeyUp(KeyInfo(KeyboardEvent(KeyID=KeyInfo.activation, Ascii="")))

    #---
    def activate(self, targetHwnd: int | None):
        """Hotkey is pressed while targetHwnd was in the foreground"""
        if self.__state is not None:
            # Hotkey pressed again while open: just make sure the prompt has the focus
            self.handler.onControllerMessage(ControllerHandler.activated)
            return
        self.targetHwnd = targetHwnd
        try:
            applications.setCurrent(targetHwnd)
        except Exception:
            logger.exception("Could not identify the application")
        for key in KeyInfo.modifiers:
            KeyInfo.modifiers[key] = False
        manager.command = None
        self.__setState(self.__commandState)

    def __setState(self, state: BaseState):
        if self.__state:
            self.__state.deactivate()
        self.__state = state
        state.activate(manager.command)
        self.handler.onTitleChanged(state.title)
        self.handler.onControllerMessage(ControllerHandler.activated)

    #---
    def cancel(self):
        self.__deactivate()

    #---
    def abandon(self):
        """The prompt lost the focus (e.g. the user clicked elsewhere): close without taking the focus back"""
        self.targetHwnd = None
        self.__deactivate()

    #---
    def execute(self, entry: str):
        commandName = self.__commandState.complatedEntry
        run: Callable[[], object] | None = None
        try:
            cmd = manager.command
            if cmd:
                # We are in option state, the entry is the option
                run = lambda: cmd.execute(commandName, entry)
            elif entry:
                manager.command = entry
                cmd = manager.command
                if cmd is not None:
                    if getattr(cmd, 'options', None) is not None:
                        # The command needs an option first
                        cmd.internallyUsedName = commandName
                        self.__setState(self.__optionState)
                        return
                    run = lambda: cmd.execute(commandName, '')
        except Exception:
            logger.exception(f"Failed to execute: {entry}")

        # Give the focus back first so the command acts on the target window
        self.__deactivate()
        if run is not None:
            time.sleep(Controller.FOCUS_SETTLE_TIME)
            try:
                run()
            except Exception:
                logger.exception(f"Command failed: {commandName}")

    #---
    def __deactivate(self):
        if self.__state:
            self.__state.deactivate()
        self.__state = None
        manager.command = None
        # Restore the focus while our window is still in the foreground, Windows only allows the foreground
        # process to change the foreground window
        self.__restoreFocus()
        self.handler.onControllerMessage(ControllerHandler.deactivated)
        if self.onDeactivated:
            try:
                self.onDeactivated()
            except Exception:
                logger.exception("onDeactivated failed")

    def __restoreFocus(self):
        hwnd = self.targetHwnd
        self.targetHwnd = None
        if not hwnd or not win32gui.IsWindow(hwnd):
            return
        try:
            win32gui.SetForegroundWindow(hwnd)
        except Exception:
            logger.warning(f"Could not give the focus back to {hwnd}", exc_info=True)


#=============================================================================
#===
#=============================================================================
if __name__ == '__main__':
    pass
