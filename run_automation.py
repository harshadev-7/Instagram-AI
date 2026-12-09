#!/usr/bin/env python3
"""Batch automation script for 4-Instagram account loop.

This script orchestrates the running of all 4 configured Instagram accounts
with independent failure handling, safety measures, and human approval options.

Usage:
    python run_automation.py [--dry-run] [--all] [--account ACCOUNT]
                             [--interval SECONDS] [--report]
"""

import argparse
import asyncio
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Dict, Any, List
import random

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent))

from backend.agent.main import InstagramAgent
from backend.video_editor.editor import VideoEditor, EditorConfig
from backend.video_editor.renderer import RenderPreset
from backend.video_editor.models import EditStyle
from backend.compliance.checker import ComplianceChecker
from backend.publishing.publisher import InstagramGraphPublisher


# Configuration
DEFAULT_CONFIG_PATH = "config/accounts.yaml"
STOP_FILE = "STOP"
KILL_SWITCH_FILE = "KILL_SWITCH"
PENDING_APPROVALS_FILE = "data/pending_approvals.jsonl"
MAX_RETRIES = 3
BASE_DELAY = 5
MAX_DELAY = 30


class SafetyMonitor:
    """Monitors and enforces safety measures during automation."""

    def __init__(self, max_errors: int = 10):
        self.max_errors = max_errors
        self.error_counts: Dict[str, int] = {}
        self.start_time = datetime.now()

    def should_stop(self) -> tuple[bool, str]:
        """Check if automation should stop."""
        # Check kill switch
        if Path(KILL_SWITCH_FILE).exists():
            return True, "kill_switch_active"

        # Check stop file
        if Path(STOP_FILE).exists():
            return True, "stop_file_detected"

        # Check error count per account
        for account, count in self.error_counts.items():
            if count >= self.max_errors:
                return True, f"error_limit_exceeded:{account}"

        return False, ""

    def record_error(self, account: str) -> int:
        """Record an error for an account."""
        self.error_counts[account] = self.error_counts.get(account, 0) + 1
        return self.error_counts[account]


async def process_single_account(
    agent: InstagramAgent,
    account_handle: str,
    dry_run: bool,
    safety: SafetyMonitor
) -> Dict[str, Any]:
    """Process a single account through the pipeline."""
    result = {
        'account': account_handle,
        'timestamp': datetime.now().isoformat(),
        'success': False,
        'errors': [],
        'post_created': False,
        'queued': False,
    }

    try:
        # Check safety
        should_stop, reason = safety.should_stop()
        if should_stop:
            result['errors'].append(f"Safety stop: {reason}")
            return result

        # Process the account
        process_result = await agent.process_account(account_handle)
        result.update(process_result)
        result['success'] = process_result.get('success', False)

    except Exception as e:
        error_msg = str(e)
        result['errors'].append(error_msg)
        safety.record_error(account_handle)
        print(f"[{account_handle}] ERROR: {error_msg}")

    return result


async def run_all_accounts_batch(
    agent: InstagramAgent,
    dry_run: bool,
    safety: SafetyMonitor,
    concurrent: bool = False
) -> Dict[str, Any]:
    """Run processing for all accounts."""

    results = {}

    if check_kill_switch():
        print("KILLED: Kill switch activated")
        return {'status': 'killed', 'reason': 'kill_switch_active'}

    accounts = list(agent.accounts.keys())

    if concurrent:
        # Process concurrently with stagger
        tasks = {}
        for i, account in enumerate(accounts):
            if safety.should_stop()[0]:
                break
            # Stagger starts
            if i > 0:
                await asyncio.sleep(random.uniform(1, 3))
            tasks[account] = process_single_account(agent, account, dry_run, safety)

        for account, task in tasks.items():
            results[account] = await task
    else:
        # Process sequentially
        for account in accounts:
            if safety.should_stop()[0]:
                results[account] = {'status': 'stopped', 'reason': 'safety_interrupted'}
                break

            results[account] = await process_single_account(
                agent, account, dry_run, safety
            )

            # Random delay between accounts
            await asyncio.sleep(random.uniform(BASE_DELAY, MAX_DELAY))

    return results


def check_kill_switch() -> bool:
    """Check if kill switch is active."""
    return Path(KILL_SWITCH_FILE).exists()


def enable_kill_switch(reason: str = ""):
    """Enable the kill switch."""
    with open(KILL_SWITCH_FILE, 'w') as f:
        f.write(f"activated_at: {datetime.now().isoformat()}\n")
        if reason:
            f.write(f"reason: {reason}\n")
    print(f"Kill switch ENABLED: {reason}")


def disable_kill_switch():
    """Disable the kill switch."""
    if Path(KILL_SWITCH_FILE).exists():
        Path(KILL_SWITCH_FILE).unlink()
    print("Kill switch DISABLED")


def create_stop_file():
    """Create stop file to halt operations."""
    Path(STOP_FILE).touch()
    print(f"Stop file created: {STOP_FILE}")


def remove_stop_file():
    """Remove stop file to resume operations."""
    if Path(STOP_FILE).exists():
        Path(STOP_FILE).unlink()
    print(f"Stop file removed: {STOP_FILE}")


def generate_daily_report(agent: InstagramAgent) -> Dict[str, Any]:
    """Generate a daily report for all accounts."""
    report = {
        'generated_at': datetime.now().isoformat(),
        'accounts': {},
        'summary': {
            'total_accounts': len(agent.accounts),
            'total_posts_today': 0,
            'total_errors': 0,
        }
    }

    for handle, config in agent.accounts.items():
        metrics = agent._get_metrics(handle)
        scheduler = agent._get_scheduler(handle)

        account_report = {
            'handle': handle,
            'niche': config.niche,
            'posts_today': metrics.posts_today,
            'posts_scheduled': scheduler.pending_count,
            'errors': metrics.error_count,
            'auto_approve': config.auto_approve,
            'daily_cap': config.daily_post_cap,
            'progress': f"{metrics.posts_today}/{config.daily_post_cap}"
        }

        report['accounts'][handle] = account_report
        report['summary']['total_posts_today'] += metrics.posts_today
        report['summary']['total_errors'] += metrics.error_count

    return report


async def run_continuous_loop(
    config_path: str,
    dry_run: bool,
    interval: int
):
    """Run automation in a continuous loop."""

    print(f"\n{'='*60}")
    print(f"STARTING CONTINUOUS LOOP")
    print(f"Config: {config_path}")
    print(f"Dry-run: {dry_run}")
    print(f"Interval: {interval} seconds")
    print(f"Stop file: {STOP_FILE}")
    print(f"Kill switch: {KILL_SWITCH_FILE}")
    print(f"{'='*60}\n")

    safety = SafetyMonitor(max_errors=10)

    while True:
        if check_kill_switch():
            print("\n[KILLED] Kill switch detected - halting loop")
            break

        if Path(STOP_FILE).exists():
            print(f"\n[PAUSED] Stop file detected - waiting...")
            await asyncio.sleep(interval)
            continue

        print(f"\n{'='*60}")
        print(f"CYCLE {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        print(f"{'='*60}")

        try:
            agent = InstagramAgent(config_path)
            agent.dry_run = dry_run

            results = await run_all_accounts_batch(agent, dry_run, safety)

            # Print summary
            success_count = sum(1 for r in results.values() if r.get('success'))
            total_count = len(results)
            print(f"\nResults: {success_count}/{total_count} accounts processed successfully")

            # Generate report
            report = generate_daily_report(agent)
            print(f"\nDaily Summary:")
            print(f"  Total posts today: {report['summary']['total_posts_today']}")
            print(f"  Total errors: {report['summary']['total_errors']}")

        except Exception as e:
            print(f"Cycle error: {e}")

        print(f"\nSleeping for {interval} seconds... (Create {STOP_FILE} to pause)")
        await asyncio.sleep(interval)

    print(f"\n{'='*60}")
    print("LOOP ENDED")
    print(f"{'='*60}")


async def main():
    """Main entry point for batch automation."""
    parser = argparse.ArgumentParser(
        description='Batch automation for Instagram accounts with safety measures',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Safety Controls:
  --stop           Create STOP file to pause automation
  --kill           Enable kill switch to halt all operations
  --resume         Remove stop file to resume operations
  --report         Generate daily report only

PowerShell Run Commands:
  # Dry-run mode (test without publishing)
  python run_automation.py --dry-run

  # Process all accounts once
  python run_automation.py --all

  # Continuous loop (hourly)
  python run_automation.py --loop --interval 3600

  # Stop automation
  python run_automation.py --stop

  # Kill switch
  python run_automation.py --kill --reason "maintenance"
"""
    )

    parser.add_argument('--dry-run', action='store_true',
                       help='Run in dry-run mode (no actual publishing)')
    parser.add_argument('--all', '-a', action='store_true',
                       help='Process all accounts once')
    parser.add_argument('--account', '-c', type=str,
                       help='Process specific account only')
    parser.add_argument('--config', '-f', type=str,
                       default=DEFAULT_CONFIG_PATH,
                       help='Path to accounts configuration')
    parser.add_argument('--concurrent', action='store_true',
                       help='Process accounts concurrently')
    parser.add_argument('--report', action='store_true',
                       help='Generate daily report only')
    parser.add_argument('--loop', action='store_true',
                       help='Run in continuous loop')
    parser.add_argument('--interval', '-i', type=int, default=3600,
                       help='Loop interval in seconds (default: 3600)')

    # Safety controls
    parser.add_argument('--stop', action='store_true',
                       help='Create stop file to pause automation')
    parser.add_argument('--kill', action='store_true',
                       help='Enable kill switch')
    parser.add_argument('--kill-reason', type=str, default='',
                       help='Reason for kill switch')
    parser.add_argument('--resume', action='store_true',
                       help='Remove stop file to resume')

    args = parser.parse_args()

    # Handle safety controls
    if args.stop:
        create_stop_file()
        return 0

    if args.kill:
        enable_kill_switch(args.kill_reason)
        return 0

    if args.resume:
        remove_stop_file()
        disable_kill_switch()
        return 0

    # Handle report only
    if args.report:
        agent = InstagramAgent(args.config)
        report = generate_daily_report(agent)
        print(json.dumps(report, indent=2, default=str))
        return 0

    # Handle continuous loop
    if args.loop:
        await run_continuous_loop(args.config, args.dry_run, args.interval)
        return 0

    # Default: single batch run
    print(f"\n{'='*60}")
    print(f"INSTAGRAM AUTOMATION BATCH RUN")
    print(f"Start: {datetime.now().isoformat()}")
    print(f"Dry-run: {args.dry_run}")
    print(f"Config: {args.config}")
    print(f"{'='*60}\n")

    safety = SafetyMonitor(max_errors=10)
    agent = InstagramAgent(args.config)
    agent.dry_run = args.dry_run

    if args.account:
        if args.account in agent.accounts:
            results = {args.account: await process_single_account(
                agent, args.account, args.dry_run, safety
            )}
        else:
            print(f"Account '{args.account}' not found in configuration")
            return 1
    else:
        results = await run_all_accounts_batch(agent, args.dry_run, safety, args.concurrent)

    print(f"\n{'='*60}")
    print("RESULTS:")
    print(json.dumps(results, indent=2, default=str))

    # Generate post-run report
    print(f"\n{'='*60}")
    print("DAILY REPORT:")
    report = generate_daily_report(agent)
    print(json.dumps(report, indent=2, default=str))

    # Check if we should stop
    should_stop, reason = safety.should_stop()
    if should_stop:
        print(f"\n[INFO] Stopping: {reason}")

    # Handle residual stop file
    if Path(STOP_FILE).exists():
        print(f"\n[INFO] Stop file will be removed on next run")

    return 0


if __name__ == '__main__':
    exit(asyncio.run(main()))