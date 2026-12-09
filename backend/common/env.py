"""Environment loading utilities for non-test CLI/server entrypoints."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Optional


def load_project_env(env_path: Optional[Path] = None, override: bool = False) -> bool:
    """Load key=value pairs from the repository `.env` file into ``os.environ``.

    Uses ``python-dotenv`` if available and falls back to a minimal stdlib parser.
    By default does not overwrite variables already set in the environment.
    """
    path = env_path or (Path(__file__).resolve().parent.parent.parent / ".env")
    if not path.exists():
        return False

    try:
        from dotenv import load_dotenv

        load_dotenv(dotenv_path=path, override=override)
        return True
    except ImportError:
        pass

    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        if override or key not in os.environ:
            os.environ[key] = value
    return True
