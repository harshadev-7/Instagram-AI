"""Instagram Operator CLI Package.

This package provides operator interfaces for monitoring and controlling
the Instagram automation system.

Modules:
    - cli: Read-only operator CLI for status checking
    - control_cli: Interactive control CLI with human approval gate
"""

from .cli import main as operator_main
from .control_cli import HumanApprovalGate

__all__ = ['operator_main', 'HumanApprovalGate']