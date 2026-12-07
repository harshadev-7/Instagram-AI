"""Read-only operator CLI for Instagram AI system.

This module provides a unified read-only status view for Claude Code operators,
exposing account status, source registrations, publishing jobs, scheduled jobs,
and integration workflows.
"""

from .cli import main, create_parser

__all__ = ["main", "create_parser"]