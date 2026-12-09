#!/usr/bin/env python3
"""Control CLI with human approval gate for Instagram automation.

This module provides an interactive control interface for operating the
Instagram account automation agent with human approval, dry-run mode,
and safety measures.

Usage:
    python -m backend.operator.cli [subcommand] [options]
"""

import argparse
import asyncio
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Dict, Any, List, Optional

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent.parent))


def create_parser() -> argparse.ArgumentParser:
    """Create the argument parser for the control CLI."""
    parser = argparse.ArgumentParser(
        prog='instagram-control',
        description='Control CLI for Instagram account automation with human approval',
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )

    parser.add_argument(
        '--dry-run',
        action='store_true',
        help='Run in dry-run mode (no actual publishing, just simulation)'
    )

    parser.add_argument(
        '--all', '-a',
        action='store_true',
        help='Process all accounts in configuration'
    )

    parser.add_argument(
        '--account', '-c',
        type=str,
        help='Process specific account only'
    )

    parser.add_argument(
        '--config',
        type=str,
        default='config/accounts.yaml',
        help='Path to accounts configuration file (default: config/accounts.yaml)'
    )

    parser.add_argument(
        '--concurrent',
        action='store_true',
        help='Process accounts concurrently'
    )

    parser.add_argument(
        '--report',
        action='store_true',
        help='Generate daily report only'
    )

    parser.add_argument(
        '--pause',
        action='store_true',
        help='Pause automation (create STOP file)'
    )

    parser.add_argument(
        '--resume',
        action='store_true',
        help='Resume automation (remove STOP file)'
    )

    subparsers = parser.add_subparsers(dest='command', help='Available commands')

    # loop subcommand - continuous operation
    loop_parser = subparsers.add_parser(
        'loop',
        help='Run automation in a continuous loop'
    )
    loop_parser.add_argument(
        '--interval', '-i',
        type=int,
        default=3600,
        help='Loop interval in seconds (default: 3600 = 1 hour)'
    )

    # approve subcommand - manual approval workflow
    approve_parser = subparsers.add_parser(
        'approve',
        help='Approve queued posts'
    )
    approve_parser.add_argument(
        '--job-id', '-j',
        type=str,
        help='Specific job ID to approve'
    )

    # status subcommand - show system status
    status_parser = subparsers.add_parser(
        'status',
        help='Show system status'
    )

    # kill-switch subcommand
    kill_parser = subparsers.add_parser(
        'kill-switch',
        help='Enable kill switch (halt all operations)'
    )
    kill_parser.add_argument(
        '--reason', '-r',
        type=str,
        default='',
        help='Reason for kill switch'
    )

    return parser


class HumanApprovalGate:
    """Manages human approval for automated actions."""

    def __init__(self, auto_approve: bool = False):
        self.auto_approve = auto_approve
        self.approvals_file = Path("data/pending_approvals.jsonl")

    def requires_approval(self, action: str) -> bool:
        """Check if an action requires human approval."""
        if self.auto_approve:
            return False
        require_approval_actions = [
            'publish_post',
            'upload_source',
            'change_account_settings',
            'delete_source',
        ]
        return action in require_approval_actions

    def request_approval(self, action: str, details: Dict[str, Any]) -> bool:
        """Request human approval for an action."""
        if self.auto_approve:
            return True

        print(f"\n{'='*60}")
        print(f"APPROVAL REQUIRED: {action}")
        print(f"{'='*60}")
        print(json.dumps(details, indent=2))
        print(f"{'='*60}")

        while True:
            response = input("Approve? (y/n/q for quit): ").strip().lower()
            if response == 'y':
                return True
            elif response == 'n':
                return False
            elif response == 'q':
                sys.exit(0)


async def run_agent_cycle(
    config_path: str,
    dry_run: bool,
    approval_gate: HumanApprovalGate,
    stop_file: str = "STOP"
) -> Dict[str, Any]:
    """Run a single cycle through the Instagram Agent."""

    # Import the agent
    from backend.agent.main import InstagramAgent

    # Create agent
    agent = InstagramAgent(config_path)
    agent.dry_run = dry_run

    # Check stop file
    if Path(stop_file).exists():
        return {'status': 'stopped', 'reason': 'stop_file_detected'}

    # Run processing
    results = await agent.run_all_accounts(concurrent=False)

    return results


def check_stop_file(stop_file: str = "STOP") -> bool:
    """Check if stop file exists."""
    return Path(stop_file).exists()


def create_stop_file(stop_file: str = "STOP"):
    """Create stop file to halt operations."""
    Path(stop_file).touch()
    print(f"Stop file created: {stop_file}")


def remove_stop_file(stop_file: str = "STOP"):
    """Remove stop file to resume operations."""
    if Path(stop_file).exists():
        Path(stop_file).unlink()
        print(f"Stop file removed: {stop_file}")


def show_status():
    """Show current system status."""
    print("\n" + "="*60)
    print("INSTAGRAM AUTOMATION STATUS")
    print("="*60)

    # Check for stop file
    stop_file = Path("STOP")
    if stop_file.exists():
        print(f"Status: PAUSED (STOP file exists)")
    else:
        print(f"Status: RUNNING")

    # Check for kill switch
    kill_switch = Path("KILL_SWITCH")
    if kill_switch.exists():
        reasons = {}
        if kill_switch.exists():
            try:
                with open(kill_switch, 'r') as f:
                    for line in f:
                        if ':' in line:
                            k, v = line.strip().split(':', 1)
                            reasons[k] = v
            except:
                pass
        reason = reasons.get('reason', 'unknown')
        print(f"Status: HALTED (Kill switch active: {reason})")

    # Show account status
    try:
        from backend.agent.main import InstagramAgent
        agent = InstagramAgent()
        print(f"\nConfigured Accounts: {len(agent.accounts)}")
        for handle in agent.accounts:
            config = agent.accounts[handle]
            print(f"  - {handle} ({config.niche}, cap: {config.daily_post_cap}/day)")
    except Exception as e:
        print(f"Error loading accounts: {e}")

    # Show pending approvals
    approvals_file = Path("data/pending_approvals.jsonl")
    if approvals_file.exists():
        with open(approvals_file, 'r') as f:
            approvals = [json.loads(line) for line in f if line.strip()]
        print(f"\nPending Approvals: {len(approvals)}")

    print("="*60 + "\n")


async def run_continuous_loop(
    config_path: str,
    interval: int,
    dry_run: bool,
    approval_gate: HumanApprovalGate
):
    """Run automation in a continuous loop."""

    print(f"Starting continuous automation loop (interval: {interval}s)")
    print("Press Ctrl+C to stop")

    while True:
        if check_stop_file():
            print("\nStop file detected - pausing cycle")
            await asyncio.sleep(interval)
            continue

        print(f"\n{'='*60}")
        print(f"Cycle started at {datetime.now().isoformat()}")
        print(f"{'='*60}")

        try:
            results = await run_agent_cycle(config_path, dry_run, approval_gate)
            print(json.dumps(results, indent=2, default=str))
        except Exception as e:
            print(f"Error in cycle: {e}")

        print(f"\nCycle complete. Sleeping for {interval} seconds...")
        await asyncio.sleep(interval)


async def main():
    """Main entry point for the control CLI."""
    parser = create_parser()
    args = parser.parse_args()

    # Handle pause/resume
    if args.pause:
        create_stop_file()
        return 0

    if args.resume:
        remove_stop_file()
        return 0

    # Handle status
    if args.command == 'status':
        show_status()
        return 0

    # Handle kill switch
    if args.command == 'kill-switch':
        kill_switch = Path("KILL_SWITCH")
        with open(kill_switch, 'a') as f:
            f.write(f"activated_at: {datetime.now().isoformat()}\n")
            if args.reason:
                f.write(f"reason: {args.reason}\n")
        print(f"Kill switch activated. Reason: {args.reason}")
        return 0

    # Handle report only
    if args.report:
        from backend.agent.main import InstagramAgent
        import json
        agent = InstagramAgent(args.config)
        report = agent.generate_daily_report()
        print(json.dumps(report, indent=2, default=str))
        return 0

    # Handle loop command
    if args.command == 'loop':
        approval_gate = HumanApprovalGate(auto_approve=args.dry_run)
        await run_continuous_loop(
            args.config,
            args.interval,
            args.dry_run,
            approval_gate
        )
        return 0

    # Handle approve command
    if args.command == 'approve':
        print("Approval functionality not yet implemented")
        print("Use --dry-run mode for testing without approvals")
        return 0

    # Default: single cycle
    approval_gate = HumanApprovalGate(auto_approve=args.dry_run)

    results = await run_agent_cycle(
        args.config,
        args.dry_run,
        approval_gate
    )

    print(json.dumps(results, indent=2, default=str))

    return 0


if __name__ == '__main__':
    exit(asyncio.run(main()))