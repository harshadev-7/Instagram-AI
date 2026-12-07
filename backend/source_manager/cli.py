"""Command-line interface for the Instagram AI Source Manager.

This module provides CLI commands for managing video sources,
checking rights status, and initiating downloads.
"""

import argparse
import sys
from pathlib import Path
from typing import Optional

from .config import Config, DownloadConfig
from .models import (
    Platform, AcquisitionMethod, AcquisitionStatus,
    RightsStatus, DownloadPermission, EditPermission, PublishPermission
)
from .logging_config import setup_logging


def create_parser() -> argparse.ArgumentParser:
    """Create the argument parser for the CLI.

    Returns:
        Configured argument parser.
    """
    parser = argparse.ArgumentParser(
        prog='instagram-ai-source-manager',
        description='Instagram AI Source Manager - Video source acquisition and rights management'
    )

    parser.add_argument(
        '-c', '--config',
        type=Path,
        default=None,
        help='Path to configuration file'
    )

    subparsers = parser.add_subparsers(dest='command', help='Available commands')

    # List platforms command
    list_parser = subparsers.add_parser('list-platforms', help='List supported platforms')

    # Status command
    status_parser = subparsers.add_parser('status', help='Check source status')
    status_parser.add_argument('uuid', help='Source UUID to check')

    return parser


def cmd_list_platforms(args) -> int:
    """List supported platforms.

    Args:
        args: Parsed arguments.

    Returns:
        Exit code.
    """
    print("Supported platforms:")
    for platform in Platform:
        print(f"  - {platform.value}")
    return 0


def cmd_status(args, config: Config) -> int:
    """Check source status.

    Args:
        args: Parsed arguments.
        config: Configuration instance.

    Returns:
        Exit code.
    """
    from .source_registry import SourceRegistry
    from .logging_config import get_logger

    logger = get_logger()
    registry = SourceRegistry(config.database.path)

    source = registry.get_by_uuid(args.uuid)
    if source is None:
        print(f"Source {args.uuid} not found", file=sys.stderr)
        return 1

    print(f"Source: {args.uuid}")
    print(f"  Platform: {source.platform.value}")
    print(f"  Acquisition Status: {source.acquisition_status.value}")
    print(f"  Rights Status: {source.rights_status.value}")
    print(f"  Download Permission: {source.download_permission.value}")
    print(f"  Edit Permission: {source.edit_permission.value}")
    print(f"  Publish Permission: {source.publish_permission.value}")

    if source.local_path:
        print(f"  Local Path: {source.local_path}")
    if source.file_size_bytes:
        print(f"  File Size: {source.file_size_bytes} bytes")

    return 0


def main(argv: Optional[list] = None) -> int:
    """Main entry point for the CLI.

    Args:
        argv: Command line arguments. Defaults to sys.argv[1:].

    Returns:
        Exit code.
    """
    parser = create_parser()
    args = parser.parse_args(argv)

    if args.command is None:
        parser.print_help()
        return 0

    # Load configuration and setup logging
    config = Config.load(args.config)
    logger = setup_logging(config.logging)

    logger.info(f"Starting source manager with command: {args.command}")

    if args.command == 'list-platforms':
        return cmd_list_platforms(args)
    elif args.command == 'status':
        return cmd_status(args, config)
    else:
        parser.print_help()
        return 0


if __name__ == '__main__':
    sys.exit(main())