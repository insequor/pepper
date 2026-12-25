"""
    Application wide settings, overridable via environment variables
"""
# Standard Imports
import os

# Hotkey to bring up the command prompt, e.g. "f13", "ctrl+alt+space"
HOTKEY = os.environ.get("PEPPER_HOTKEY", "f13")

LOGLEVEL = os.environ.get("LOGLEVEL", "DEBUG")
