# Instagram AI - Backend Package
"""Backend modules for Instagram AI automation."""

import sys

if not any(mod in sys.modules for mod in ("pytest", "_pytest")):
    from backend.common.env import load_project_env

    load_project_env()