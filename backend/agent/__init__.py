"""Instagram Account Automation Agent Package.

This package provides the main automation agent for managing multiple
Instagram accounts with rights-respecting workflows.
"""

from .main import InstagramAgent, AccountConfig, main

__all__ = ['InstagramAgent', 'AccountConfig', 'main']
__version__ = '0.1.0'