"""
    Application wide settings, overridable via environment variables
"""
# Standard Imports
import os

# Port for the local web server. 8080 is often taken (WSL, dev servers), so default to something less common
SERVER_PORT = int(os.environ.get("PEPPER_PORT", "8765"))
