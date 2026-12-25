# Pepper: architecture and technology review

*Review of branch `revitalize` at `26b0b2e`, 2026-12-25. Scope: architecture and technology choices, not code style or individual bugs. Line references are `path:line` against this commit. Claims I'm not sure of are marked **(unverified)**.*

---

## Executive summary

**What Pepper is:** a Windows, keyboard-first command layer in the style of Enso. A global hook holds CapsLock as a quasimode. A small overlay shows what you typed and the commands that match. Commands are Python plugins that act on the application that had focus: they insert text, drive Office through COM, and so on. The long-term aim is a hub for small personal tools.

**Verdict:** the *product idea* and the *core interaction code* (the controller state machine, which goes back to 2007) are sound. The *runtime architecture* built around them in 2023 is not. It has three problems:

1. **The process model works against the hard requirement.** The keyboard hook, the controller and the overlay all live in **one** process (`commandprompt/view.py:253-287`). Yet every activate, execute and cancel signal leaves that process, goes to the main process, and is echoed back over a single shared `multiprocessing.Pipe` (`app/__main__.py:23-39`, `controller.py:572`). The key-buffering and timeout code added in the latest commit (`controller.py:472-478`, `504-518`) works around the latency and races this round trip creates. The relay also cannot work as a broadcast hub: one pipe end is shared by several child processes, so each message reaches only one reader.
2. **The UI stack is far heavier than what it draws, and it is used in the most expensive way.** pywebview loads pythonnet, the .NET CLR, WinForms and Edge WebView2, all to draw a title, one text line and nine list items. The whole HTML document is re-loaded with `load_html` on every keystroke and selection change (`view.py:225-226`). Three UI approaches sit side by side, and none is finished: Python-generated HTML, an unused `js_api` class, and server-rendered pages with a JavaScript copy of the state machine (`webserver/static/test/commandprompt.js`).
3. **The embedded web server (FastAPI + NiceGUI + uvicorn + web.py) has no job yet.** It costs about a second of imports, a whole process and an unauthenticated localhost port.

**Recommendation:** **stay with Python, but collapse to one process with an explicit threading model.** That means a hook thread that only decides and enqueues, a UI thread that owns a non-activating overlay, and a COM-initialized worker thread that runs commands. Give plugins a small, explicit API (a context object in, actions out). Drop the web server, NiceGUI, web.py and the `keyboard` package for now. Keep pywebview only if you render one page once and push state into it. Otherwise replace it with a native overlay window.

Design the plugin boundary so that the input shell (hook, quasimode, overlay, text injection) *could* later be rewritten natively, in AutoHotkey v2 or C#, without touching plugins. Do that only if measured hook reliability in Python turns out to be insufficient. Python is the right language for the *plugins*. It is acceptable, though not ideal, for the *input shell*.

---

## 1. What the product actually is, and its hard requirements

Pepper is not a launcher. Launchers like PowerToys Run, Flow Launcher and Alfred take focus, show a search box, and launch things. Pepper's distinguishing traits come from Enso:

- **A quasimode on a key that is normally useless.** You hold CapsLock, type, and release to execute. A tap-then-type mode with Enter exists as a fallback. Typing happens *while the target app keeps focus*: the hook swallows the keys, and they never reach the app.
- **Context awareness.** The command set and behaviour depend on the window that was in front when you pressed CapsLock (`applications/__init__.py:38-65`).
- **Acting on that app.** It inserts accented characters, reads or replaces the selection, and automates OneNote and Outlook through COM. This is the reason Pepper exists. The README says Outlook macros are blocked by policy.
- **Personal scripting.** Commands are small Python modules the author edits and reloads (`commander.py:190-224`, the `refresh` built-in).

From that, the hard requirements, roughly in priority order:

| # | Requirement | Why it is hard on Windows |
|---|---|---|
| R1 | **Reliable key suppression and no stuck keyboard.** The CapsLock-down to first-key latency must be imperceptible, well under 50 ms. The hook must never be dropped, and the keyboard must never be left swallowed. | `WH_KEYBOARD_LL` callbacks run on the installing thread's message loop. If one exceeds `LowLevelHooksTimeout`, Windows skips it. On Windows 7 and later it can **silently remove the hook** (documented for `LowLevelKeyboardProc`; capped at about 1 s since Windows 10 1709 **(unverified exact numbers)**). A missed key-up leaves modifier state wrong. |
| R2 | **Focus discipline.** Don't steal focus. If you do, return it reliably. | Foreground-lock rules restrict `SetForegroundWindow`. A background process that did not receive the last input usually cannot take the foreground. Whether a low-level-hook owner counts as having "received the input" is **unverified**. |
| R3 | **Text injection into arbitrary apps.** Unicode, the selection, and the clipboard without destroying it. | `SendInput` with `KEYEVENTF_UNICODE` versus the clipboard plus Ctrl+V. Your own hook sees injected events (`LLKHF_INJECTED`). **UIPI**: a non-elevated process can neither inject into nor, to my understanding, hook keys for an elevated foreground window **(unverified for LL hooks; AutoHotkey documents this limitation)**. |
| R4 | **Office automation.** OneNote and Outlook through COM. | COM apartments: objects belong to the STA thread that created them, and that thread needs a message pump. Office calls can block for seconds or raise modal dialogs. |
| R5 | **Plugin extensibility.** Easy to write, reloadable, and failure-isolated enough that a broken or slow plugin cannot break R1. | |
| R6 | **All-day background residency.** Low idle CPU and memory, tray icon, survives sleep, resume and session lock, logs to a file. | |
| R7 | **Startup and packaging.** Starts at login in about a second, and installs on a locked-down corporate machine. | Unsigned binaries with global keyboard hooks look like keyloggers to EDR. |

R1 to R3 are the product. Everything else is secondary. The current codebase spends most of its complexity on R7-adjacent and "hub" concerns (processes, web server) before R1 to R3 are solid.

---

## 2. Is the architecture right for those requirements?

### 2.1 Process model: multiple processes and a pipe relay

What exists:

```
main process (app/__main__.py)          imports commandprompt + webserver (NiceGUI etc.)
 ├─ UvicornServer process               FastAPI + NiceGUI, does not use the pipe
 ├─ listenKeyboard process              returns immediately (quickaccess.py:43), dead
 └─ startWebView process                pynput hook thread + Controller + pywebview UI thread
                                        + pipe-reader thread that also executes commands
```

All children receive the **same** `childConnection` (`app/__main__.py:23-30`). The main loop receives a message and sends it back on its own end (`app/__main__.py:34-39`). So the "broadcast to all children" comment is not what happens. A pipe is point-to-point, and with several processes reading the same end, each message reaches whichever process reads first. The Python docs warn that two readers on the same end can corrupt data. It only works today because exactly one child reads.

The critical path for one CapsLock press is:

```
hook thread ──send──▶ pipe ──▶ main process ──send──▶ pipe ──▶ reader thread ──▶ Controller.activate ──▶ window.show
```

Source and destination are the **same process**. The relay adds two pickling round trips and a context switch through another process. It also adds a window in which keys arrive before the controller has a state. The 2026 commit's buffer-and-replay logic with a 2-second fail-safe (`controller.py:472-478`, `504-518`, `629-644`) is a careful fix, but for a problem the architecture created. Execute and cancel take the same detour (`controller.py:214`, `220`).

The old wx design (`py/ui/controller.py:524-530`) did the right thing in one line: the hook callback calls `wx.CallLater(1, ...)` to hand off to the UI thread in the same process. That is the pattern to return to.

**Is multiprocessing ever justified here?** Yes, for **isolation**: running untrusted or slow plugins, or COM calls that can hang, so they cannot stall the hook. But then the boundary should be "core ⇄ plugin host" with request/response semantics. It should not be "every subsystem is a process and the main process is a dumb echo". Today the plugins and COM run *in the same process as the hook*, which is exactly the coupling isolation should prevent. The current split pays all the cost of multiprocessing for none of its benefit.

**Process-local state makes the "hub" idea harder, not easier.** App awareness is a module global (`applications.current`, `applications/__init__.py:20`) in the webview process. No other sub-app can see the context. Spawn-based multiprocessing on Windows also re-imports heavy modules in each child. The main relay process imports NiceGUI, pywebview, pywinauto and `keyboard` just to forward dicts (`app/__main__.py:11-12`).

### 2.2 Threading inside the window process

| Thread | Does | Problem |
|---|---|---|
| pynput hook thread | state machine, `KeyInfo`, sends on the pipe | Fine in principle, but it shares the GIL with everything below. |
| pywebview/WinForms UI thread | window | `load_html` per keystroke (see 2.3). |
| `startCallback` reader thread (`view.py:264-285`) | activates, **and runs commands**, including COM and `send_keys` | Commands run on an arbitrary thread with no COM apartment discipline. While a command runs, further pipe messages wait. |

Two further consequences:

- **COM affinity.** `msonenote.py:50` calls `Dispatch('OneNote.Application')` **at import time**. That import happens on the window process's main thread during `Controller.__init__ → manager.refresh()` (`controller.py:481`, via `commands/notes.py`). The object is then used from the reader thread. That is cross-apartment use without marshalling. It may work by accident through the implicit MTA, or fail intermittently with `RPC_E_WRONG_THREAD`, or "CoInitialize has not been called" **(unverified which happens here)**. It also means *starting Pepper starts OneNote*. COM work belongs on one dedicated thread that calls `CoInitialize`, owns the Office objects and pumps messages.
- **GIL and hook latency.** The hook callback is Python. A long, GIL-holding operation on another thread delays it: XML parsing of a OneNote page, HTML string building, a large import. Usually that delay is microseconds to milliseconds and harmless. The risk is in the tail, and the consequence (R1) is severe. The fix is structural: the hook thread does almost nothing, and nothing heavy runs in the hook's process without yielding.

### 2.3 How the UI is rendered

`WebViewControllerHandler` builds an HTML string with `<font>` tags and calls `window.load_html()` on every text change, options change and selection change (`view.py:157-226`). A single keystroke can trigger two or three full document loads in WebView2. Each one is a navigation, with parsing, layout and possible flicker, marshalled to the UI thread through pythonnet. It is the most expensive way to use a webview. The `commands.html` file is read and discarded (`view.py:250-253`), and the `/show` URL handed to `startWebView` is never used (`commandprompt/app.py:27`).

Meanwhile the web server hosts a *second* implementation of the prompt. It is a `web.py` template plus `commandprompt.js` (224 lines), which re-implements key codes and modifier handling in the browser and calls `.focus()` on an input (`commandprompt.js:85,108`). That is the *opposite* focus model to the hook-based one.

**Which focus model is right?** The Enso model, which Pepper's controller already implements, is: **the overlay never takes focus, and the hook swallows keys while the quasimode is active.** Its big advantage is that R2 almost disappears: nothing needs restoring, `GetForegroundWindow` at activation is the target, and the target never lost focus. The code currently half-follows it. It records the foreground window, then tries `set_focus` on cancel and `SetForegroundWindow` on execute (`controller.py:588-592`, `647-652`). That is only necessary because `window.show()` on a pywebview window may activate it. The overlay should be a **non-activating, topmost, tool window** (`WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TOPMOST`, shown with `SW_SHOWNOACTIVATE`). pywebview does not expose this directly. You would have to patch the style on the HWND with pywin32, and WebView2 may still grab focus when it initializes or is clicked **(unverified)**. A native window gives this behaviour for free.

The browser-style prompt (focusable input box, keys handled in JavaScript) is a legitimate *alternative* design. It is a launcher design. It works for the tap-then-type mode, but it cannot do the quasimode, which needs the hook anyway. Pick one. For Pepper it should be the hook-plus-non-activating-overlay model.

### 2.4 The embedded web server

`webserver/__init__.py` starts uvicorn in its own process. It mounts NiceGUI on FastAPI at import time (`webserver/__init__.py:76-81`; the page shows a random picsum image) and adds a `web.py` template router (`routers/test.py:12-46`). `DEVELOPMENT.md` is candid: "I am not sure if we will need this yet". My assessment:

- **Cost:** about 0.7 s of NiceGUI import plus about 0.3 s for FastAPI/uvicorn (measured cold import on this machine: `nicegui` 936 ms and `fastapi, uvicorn` 523 ms, against a 227 ms baseline for bare `python -c pass` through `uv run`). It also costs a whole process, an open port (with a fixed-port collision already hit, hence `PEPPER_PORT`), and two template systems.
- **Risk:** an unauthenticated localhost HTTP server. Once it gains an "execute command" or "insert text" endpoint, any local process and potentially a browser page (CSRF, DNS rebinding) can drive your keyboard and Office. It needs a token, `Host` checks and no CORS if it ever comes back.
- **Fit:** NiceGUI is a good way to build quick local dashboards in Python. If the "hub" grows tool UIs such as a settings page, a PR list or a notes browser, a local web UI is a reasonable choice. But it does not belong on the hotkey path, it does not need its own process, and it is not needed yet.

**Drop it now.** Re-add it later as an optional in-process thread when a concrete tool needs a rich UI. pywebview can also host that UI directly through `js_api` without any server, as the author's own spike notes (`spikes/pywebview_sample.py:13-18`).

### 2.5 Commands and app awareness

The command model (`commander.py`) dates from 2007 and shows it:

- **Constructor signature `Command(ui, wx, manager)`** (`commander.py:152`). `ui` and `wx` are `None` now, so built-ins that use them, such as `capslock`, `show log window` and `hide log window`, cannot work (`commands/builtins_.py:42,54,62`). The `capslock` command matters more than it looks: once CapsLock is hijacked, the user needs *some* way to toggle it, and `ui.sendKeys` raises `NotImplementedError` (`ui/__init__.py:92-96`).
- **Loading:** the commands folder is appended to `sys.path` and modules are imported by bare stem (`commander.py:201-212`). A plugin named like a stdlib or third-party module (`script`, `notes`, `test`) can shadow or be shadowed. There is no user plugin folder: commands live inside the installed package.
- **App awareness** is a global `applications.current` chosen by window class (`applications/__init__.py:38-65`). Commands don't declare which apps they apply to, so the list cannot be filtered by context. That filtering is the main UX payoff of context awareness. The Outlook branch imports a module that no longer exists in `src` (`applications/__init__.py:58`). Everything degrades silently to `DefaultApplication`.
- **Four ways to send keys** coexist: `keyboard.send` (`defaultapplication.py:21,27`), `pywinauto.keyboard.send_keys` (`commands/accents.py:70`), `ui.sendKeys` (not implemented) and the old `SendKeys`. They need to become **one** `insert_text` / `send_keys` service. That service should mark or recognize its own injected events (`LLKHF_INJECTED`) instead of relying on the cross-thread `__inExecution` flag (`controller.py:529,556,653`).

What is *good* and worth keeping: the controller's state machine (transient → quasimodal / non-quasimodal → option state) is clear, tested in spirit by decades of use, and independent of the UI through `ControllerHandler`. The command/option two-step (pick a command, then pick or type an argument) is a good, simple interaction model. `MSOneNote` is a useful, working wrapper over the OneNote COM XML API, which the spikes show was the only viable route (REST was blocked by MFA and app registration, `spikes/msonenote_with_rest.py:2-7`; UI Automation via pywinauto was brittle).

**Suggested model.** A plugin registers commands declaratively and receives a context:

```python
@command("note {text}", apps=["onenote", "*"])
def note(ctx: Context, text: str) -> None:
    ctx.onenote.new_page(notebook="SPLM", section="Pepper", title=text)

# ctx: target hwnd/class/process, selection() / clipboard (lazy), insert_text(),
#      app wrappers (lazy COM, created on the COM thread), settings, log
```

The core owns threading, COM and injection, and plugins stay small and synchronous. The boundary is narrow enough to later run plugins in a separate process, or to drive them from a non-Python shell (see section 4).

### 2.6 Plugin mechanism, isolation and reload

In-process `importlib.reload` is the right call for a personal tool: instant iteration. The missing piece is **failure isolation from the hook**. Run every command on a worker thread with a timeout and logging, never on the hook thread or UI thread. Keep the hook process lean so a misbehaving plugin cannot starve R1. Out-of-process plugin hosting is the next step *if* that proves insufficient. It is not the first step.

---

## 3. Is the tech stack compatible with that approach?

| Component | Version here | Fit | Notes |
|---|---|---|---|
| **pynput** (LL hook, `win32_event_filter` + `suppress_event`) | 1.8.2 | **OK, keep (or replace with ~100 lines of ctypes)** | Maintained, but slowly. Per-event filtering with suppression is exactly what is needed. Suppression works by raising an exception from the filter, which is a little magic but works. It only gives you `WM_KEYDOWN/UP` decisions in `controller.py:69-81`. `WM_SYSKEYDOWN/UP` (Alt combos, F10) pass through unsuppressed, so keys typed with Alt held leak into the target app during the quasimode. A hand-written `SetWindowsHookExW` with ctypes is small, removes a dependency and gives full control over the injected flag and timing. |
| **keyboard** (boppreh) | 0.13.5 | **Drop** | Effectively unmaintained since about 2020 **(verify)**. It installs a *second* global hook when used, and here it is only used for `send("ctrl+c")` (`defaultapplication.py:21,27`) and in dead code (`quickaccess.py`). Two hook libraries in one process is asking for ordering surprises. |
| **pywebview** → WinForms → **pythonnet** → .NET → **Edge WebView2** | 6.2.1 / pythonnet 3.2.1 | **Questionable for the overlay; OK for future tool windows** | Mature and actively maintained. But the chain Python→CLR→WinForms→WebView2 costs about 0.8 s of import (`webview` + winforms measured at 1047 ms cold), plus WebView2 child processes (typically 100 MB or more combined **(unverified for this machine)**), for a 10-line list. Non-activating windows are not a first-class option. pythonnet on a brand-new CPython (3.14) is the most fragile link in the stack: it is the first thing to break on a Python upgrade. Use it with **one page loaded once**, updated through `evaluate_js` or the `js_api`, if you keep it. |
| **FastAPI / uvicorn / NiceGUI / web.py** | 0.168 / 0.58 / 4.2 / 0.76 | **Drop for now** | All fine libraries, but not needed (see 2.4). `web.py` alongside FastAPI is an odd pairing: if templates are needed, Jinja2 is FastAPI's native choice. |
| **pywinauto** | 0.6.9 | **Drop from the core; keep for experiments** | Releases have been slow for years **(verify current status)**. In the core it is used only for `HwndWrapper.set_focus` (`controller.py:17,610`), `send_keys` (`accents.py:70`) and the clipboard (`ui/__init__.py:24`). Each of these is a few lines of pywin32 or ctypes. `send_keys` also interprets `+^%~(){}` as modifiers, so it is the wrong primitive for "insert this literal text". Its UIA backend remains useful for app-specific automation where no COM API exists. That use belongs in plugins. |
| **pywin32 / win32com** | 312 | **Keep, it is the strongest part of the stack** | The de facto Python COM client. OneNote and Outlook automation work well with it *if* used from a dedicated STA thread with `pythoncom.CoInitialize()` and objects created lazily on that thread. Consider `gencache.EnsureDispatch` for Outlook constants. `comtypes` is already installed transitively as an alternative. |
| **pytz** | 2026.6 | Drop | `zoneinfo` / `datetime.timezone.utc` covers the single use in `msonenote.py`. |

**Windows-specific constraints, against the stack:**

- *LL hook timeout* (R1): independent of language. The rule is "do nothing in the callback". Python makes the rule *more important* because of the GIL. It does not make it impossible.
- *Foreground lock* (R2): avoid the problem with a non-activating overlay. pywebview makes that harder, a native window makes it easy.
- *UIPI* (R3): no Python-level fix. Getting hooks and injection into elevated windows needs either running Pepper elevated, which is not advisable all day, or a `uiAccess="true"` manifest on a **signed** exe installed under Program Files. That route is realistic only for a compiled launcher (C#, Rust, AutoHotkey compiled), not for `python.exe` launched through `uv` **(unverified whether a signed custom Python launcher could carry uiAccess)**. For a personal tool, "doesn't work over elevated windows" is probably acceptable, but it should be a conscious choice.
- *Interop between the pieces:* pythonnet/WinForms requires the webview on the main thread. The hook needs a thread with a message loop. COM needs an STA thread. Each library wants to own "the" loop. This is manageable in one process with three explicit threads and queues between them. It is unmanageable when the loops are spread across processes and stitched together with a shared pipe.

---

## 4. Language choice

The author chose Python for accessibility and welcomes the question. My assessment of each option against R1 to R7 and the author's needs follows.

| Option | Hook, quasimode, injection (R1-R3) | Office COM (R4) | Plugins (R5) | Footprint, startup, packaging (R6-R7) | Accessibility for author |
|---|---|---|---|---|---|
| **Python (current)** | Workable with discipline; GIL tail-latency risk; no uiAccess | Good (pywin32) | **Excellent**: reload, REPL, huge ecosystem | Medium-poor: about 1-2 s startup with the current deps; packaging (PyInstaller or Nuitka on 3.14 + pythonnet) is fiddly; `uv sync` is fine for personal use | **High** |
| **C# / .NET 8-10** | **Excellent**: P/Invoke hooks, WinForms/WPF non-activating windows trivially, `SendInput` | **Best in class** (dynamic COM, Office PIAs, Outlook object model is designed for it) | Good: assemblies, or embed a scripting host; C# scripting (Roslyn) works but is heavier | Good: single-file publish, fast startup, easy to sign | Medium; the author would be learning a language |
| **AutoHotkey v2** | **Excellent**, this is literally what it is for; CapsLock quasimode in a few lines; `SendText`; compiled exe can be signed and use uiAccess | Good (`ComObject`), less ergonomic for XML-heavy OneNote work | Weak for larger code: quirky language, small library ecosystem | Tiny, instant startup | High for small scripts, low for structured programs |
| **Rust** (windows-rs, maybe Tauri) | Excellent | Possible but verbose | Poor for personal scripting unless embedding Python or Lua | Excellent | **Low** |
| **Go** | OK through syscall | Poor (go-ole) | Poor | Good | Medium |
| **Electron / Tauri** | Hook needs native module (uiohook) | Poor/indirect | JS plugins | Electron heavy; Tauri fine | Medium |
| **Existing launchers** (PowerToys Run / Command Palette, Flow Launcher: Flow supports Python plugins over JSON-RPC) | **No quasimode**; they take focus; context of previous window is not a first-class plugin input **(unverified for Command Palette)** | Through plugin code | Free, and their ecosystems are large | Free, installed and maintained by others | High |

Observations:

- **Where Python shines:** writing the *commands*. That means Office COM through pywin32, parsing OneNote XML, calling REST APIs (the old `cmdPR`), clipboard and text transforms, and instant reload. This is most of the code you will write over the project's life.
- **Where Python is merely tolerable:** the *input shell*: a sub-millisecond hook in a garbage-collected, GIL-bound interpreter, a non-activating overlay through a CLR bridge, signing and uiAccess. These pieces are small (perhaps 500-800 lines in any language), rarely change once right, and are where all the Windows-specific hard parts live.
- **Existing launchers** solve UI, packaging and maintenance for free, but give up the quasimode and focus-preserving model, which is Pepper's reason to exist. They are a good *fallback* if the author decides the interaction model matters less than getting commands working. One cheap middle ground is an AutoHotkey one-liner that maps CapsLock to the launcher's hotkey, with Python plugins in Flow Launcher.

**Hybrid that keeps Python where it shines:** a small native **input shell** that owns the hook, quasimode, overlay, target-window capture and text injection, plus a **Python plugin host** that owns commands and COM. They talk over a narrow protocol such as JSON lines over stdin/stdout or a named pipe:

```
shell → host:  {"op":"list", "ctx":{"hwnd":..., "class":"Framework::CFrame", "exe":"ONENOTE.EXE"}}
host  → shell: {"commands":[{"name":"note","args":"text"}, ...]}
shell → host:  {"op":"run", "command":"note", "arg":"Meeting with X", "ctx":{...}}
host  → shell: {"actions":[{"insert_text":"..."}]}   # or it just does COM work itself
```

The best shell candidates are **AutoHotkey v2** (lowest effort, the author can read it, excellent at R1 to R3) or **C#** (most robust, best COM and UI, steeper learning). Either way, a hung or crashing plugin cannot freeze the keyboard: the shell keeps a timeout and simply closes the overlay.

---

## 5. Recommendations

### 5.1 Recommended direction: "one Python process, three threads, a real plugin API"

Stay in Python, because that keeps the author productive and the plugins pleasant. Restructure so the architecture serves R1 to R3:

```
pepper.exe (one process)
 ├─ Hook thread      pynput or ctypes WH_KEYBOARD_LL; runs the Controller state machine (pure, fast);
 │                   decides suppress/pass; posts UI updates + "run" requests to queues. Nothing else.
 ├─ UI thread        overlay window (non-activating, topmost, tool window); tray icon; renders state
 │                   snapshots from a queue. Owns the event loop.
 └─ Worker thread    CoInitialize'd STA; owns Office COM objects (lazy); runs plugin commands with
                     timeout + logging; performs text injection via one SendInput-based service.
```

Plus:
- Plugins come from `%APPDATA%\pepper\commands` and the built-in folder, are loaded by file path under a namespaced module name (not `sys.path`), use decorator-based registration with `apps=[...]` filters, and receive a `Context`.
- File logging, a tray menu (reload, exit, open log), and a "toggle CapsLock" escape hatch.

**UI choice inside this design** (pick one):

| Option | Pros | Cons |
|---|---|---|
| **pywebview, single page, state pushed by JS** | Keeps HTML/CSS styling; same tech can host richer tool windows later; already working on 3.14 | About 1 s startup and heavy memory; pythonnet fragility; non-activation needs HWND hacks |
| **Native minimal overlay** (tkinter `overrideredirect` + win32 ex-styles, or a pywin32 layered window) | Zero extra deps, instant, trivially non-activating | Plain look; DPI and theming are manual |
| **PySide6 / Qt** | Solid native widgets, `Qt.WindowDoesNotAcceptFocus`, real tray, good for future tool windows | Large dependency (~100 MB+), another framework to learn |

My pick: start with **a native minimal overlay** to get R1 and R2 rock solid, which is what the old wx version had. Reserve pywebview or NiceGUI for *tool windows* that genuinely need rich UI, opened on demand.

### 5.2 Alternatives with trade-offs

- **B: native shell + Python plugin host (the hybrid in section 4).** It is the most robust option, unlocks uiAccess and signing, and isolates plugins. The cost is two languages and a protocol. Move here if, after 5.1, you see dropped hooks, stuck keys or latency you can feel. Starting with AutoHotkey v2 as the shell is a weekend-sized experiment.
- **C: all-in C#.** This is the best end state for robustness and Office, and the best for distribution to colleagues. The cost is a rewrite and losing Python's scripting convenience, unless you embed Python later (pythonnet in reverse, or a Python sidecar), which leads back to B.
- **D: adopt Flow Launcher (Python plugins) or PowerToys Command Palette.** This is the least effort and gives up the quasimode and focus model. It is sensible if the true goal is "Outlook/OneNote helpers", not "Enso".

### 5.3 Incremental path from the current code

Each step leaves a working app.

1. **Collapse the processes.** Run the controller and the webview in the main process. Replace `manager.sendMessage(...)` round trips with an in-process `queue.Queue` from the hook thread to a dispatcher. Delete the pipe relay, `quickaccess.py`, and the activation buffer and timeout. With no round trip, activation can be synchronous on the hook thread for the state change, with only the UI update queued.
2. **Stop the web server from starting.** Remove `webserver` from `apps` and drop `fastapi`, `uvicorn`, `nicegui`, `web-py` and `pytz` from the dependencies. Keep the folder on a branch if you like.
3. **Fix the UI update path.** Either load one page once and push `{title, entry, items, selected}` through `evaluate_js`, or swap in a minimal native overlay. Make it non-activating, then delete the focus-restore and `SetForegroundWindow` code. Measure the time from CapsLock down to the overlay being visible.
4. **Introduce the worker thread with `CoInitialize`.** Move command execution there. Make `msonenote.app` lazy, so there is no `Dispatch` at import. Add per-command timeouts and logging.
5. **One injection service.** Use `SendInput(KEYEVENTF_UNICODE)` for text and clipboard-preserving Ctrl+C/V for selection. Recognize `LLKHF_INJECTED` in the hook. Drop `keyboard` and the core use of `pywinauto`. Handle `WM_SYSKEY*` in the filter.
6. **New plugin API.** Add `Context`, decorator registration, `apps=` filters, a user plugin folder and path-based loading. Write a shim so the existing `Command` classes keep working during migration. Restore `capslock`, `refresh` and `exit` as built-ins that don't depend on `ui` or `wx`.
7. **Residency polish.** Add a tray icon, file logging, autostart, and a re-hook on resume from sleep and session unlock (**unverified** whether hooks are dropped on resume; at minimum, add a self-test that re-installs the hook if no events arrive for a long time while there is user input).
8. **Then decide** with data. If R1 metrics such as missed suppressions or activation latency are good, continue in Python. If not, extract the shell (hook, controller, overlay, injection) into AutoHotkey v2 or C# behind the protocol from section 4. Steps 4 to 6 will already have made plugins independent of the shell.

### 5.4 Keep and drop

**Keep:** the controller state machine (`controller.py:125-457`), the command/option interaction model, the OneNote COM wrapper (`applications/msonenote.py`), the window-class-based app detection (extend it with process exe name), pywin32, pynput (or a ctypes equivalent), uv, the tests, and `spikes/` as a lab notebook.

**Drop:** the multiprocessing pipe relay (`app/__main__.py`, `commandprompt/app.py`), `quickaccess.py`, the per-keystroke `load_html` HTML builder, the unused `Api`/`commands.html` js_api path, the web server stack (FastAPI, uvicorn, NiceGUI, web.py) for now, the `keyboard` package, pywinauto in the core, pytz, the `(ui, wx, manager)` plugin signature, the `Singleton`/global `manager`, and the `py/` folder once anything useful (Outlook wrapper, GTD and PR commands) has been ported. It remains in git history.

### 5.5 Biggest risks

1. **Silent hook loss or a stuck keyboard (R1).** This is the failure that makes users uninstall. Mitigate with a minimal hook callback, a watchdog, an always-available escape (Esc, or a timeout that releases the quasimode), and logging of every suppress decision at debug level.
2. **Corporate EDR or policy.** A process with a global keyboard hook plus input injection plus COM automation of Outlook looks like malware behaviour. It may be blocked or flagged, especially once packaged as an unsigned exe. Check with IT early. This risk is language-independent, but signing is easier with a compiled shell.
3. **The pythonnet / new-CPython treadmill.** Pinning to Python 3.14 plus pythonnet plus WebView2 means every Python upgrade can break the UI layer. A native overlay removes this dependency.
4. **COM fragility.** Outlook security prompts, OneNote "new Outlook / new OneNote" variants, and Office updates can change or remove COM surfaces. In particular, OneNote for Windows 10 never had this COM API, and the "new Outlook" does not support COM add-ins or automation **(verify against current Microsoft roadmap)**. If the employer moves to new Outlook, the Outlook part of the vision needs Graph instead. The spike shows Graph is currently blocked by app registration.
5. **Scope creep toward "hub" before the core is solid.** Most of the 2023 complexity (processes, web server, NiceGUI) serves a future that is not yet defined. Get CapsLock → type → act on the app flawless first. The hub can grow from a stable core and a good plugin API.
