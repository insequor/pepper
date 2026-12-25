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

Press `CapsLock` to open the command prompt. Either hold it while typing and release to execute (quasimodal), or
tap it, type, and press `Enter` (`Esc` cancels). The `exit` command closes the application.

The local web server listens on port 8765 by default, override it with the `PEPPER_PORT` environment variable.

## Running the tests

```
uv run python test/commandprompt/commander_test.py
```
