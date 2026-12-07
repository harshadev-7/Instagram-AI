"""Command-line interface for the Instagram AI Scheduler.

This module provides CLI commands for managing scheduled jobs,
accounting for publishing operations, and monitoring scheduler status.
"""

import argparse
import sys
import json
from datetime import datetime
from pathlib import Path
from typing import Optional, List

from .models import SchedulerJob, SchedulerJobStatus, SchedulerJobResult, RetryPolicy
from .config import SchedulerConfig
from .logging_config import setup_logging


def create_parser() -> argparse.ArgumentParser:
    """Create the argument parser for the CLI.

    Returns:
        Configured argument parser.
    """
    parser = argparse.ArgumentParser(
        prog='instagram-ai-scheduler',
        description='Instagram AI Scheduler - Scheduled job management for publishing'
    )

    parser.add_argument(
        '-c', '--config',
        type=Path,
        default=None,
        help='Path to configuration file'
    )

    parser.add_argument(
        '-d', '--db',
        type=str,
        default='data/scheduler.db',
        help='Path to scheduler database'
    )

    subparsers = parser.add_subparsers(dest='command', help='Available commands')

    # List jobs command
    list_parser = subparsers.add_parser('list', help='List scheduled jobs')
    list_parser.add_argument(
        '-s', '--status',
        type=str,
        choices=[s.value for s in SchedulerJobStatus],
        help='Filter by job status'
    )
    list_parser.add_argument(
        '-a', '--account',
        type=str,
        help='Filter by target account'
    )
    list_parser.add_argument(
        '-n', '--limit',
        type=int,
        default=50,
        help='Maximum number of jobs to list'
    )
    list_parser.add_argument(
        '--json',
        action='store_true',
        help='Output in JSON format'
    )

    # Schedule job command
    schedule_parser = subparsers.add_parser('schedule', help='Schedule a new job')
    schedule_parser.add_argument('source_uuid', help='Source video UUID')
    schedule_parser.add_argument('target_account', help='Target Instagram account')
    schedule_parser.add_argument('video_path', help='Path to processed video')
    schedule_parser.add_argument('--caption', type=str, default='', help='Caption for the post')
    schedule_parser.add_argument('--hashtags', type=str, nargs='*', default=[], help='Hashtags')
    schedule_parser.add_argument(
        '--scheduled-time',
        type=str,
        default=None,
        help='When to execute (ISO format or "+30m" for relative)'
    )
    schedule_parser.add_argument('--max-retries', type=int, default=3, help='Maximum retry attempts')

    # Cancel job command
    cancel_parser = subparsers.add_parser('cancel', help='Cancel a job')
    cancel_parser.add_argument('job_uuid', help='Job UUID to cancel')

    # Process job command
    process_parser = subparsers.add_parser('process', help='Process a queued job')
    process_parser.add_argument('job_uuid', help='Job UUID to process')

    # Stats command
    stats_parser = subparsers.add_parser('stats', help='Show scheduler statistics')
    stats_parser.add_argument('--json', action='store_true', help='Output in JSON format')

    # Run command (scheduler loop)
    run_parser = subparsers.add_parser('run', help='Run scheduler in foreground')
    run_parser.add_argument(
        '--check-interval',
        type=int,
        default=10,
        help='Seconds between job checks'
    )

    return parser


def cmd_list(args, config: SchedulerConfig) -> int:
    """List scheduled jobs.

    Args:
        args: Parsed arguments.
        config: Configuration instance.

    Returns:
        Exit code.
    """
    from .database import SchedulerDatabase

    db = SchedulerDatabase(str(args.db))

    # Determine which jobs to retrieve
    if args.status:
        status = SchedulerJobStatus(args.status)
        jobs = db.get_by_status(status, limit=args.limit)
    elif args.account:
        jobs = db.get_by_target_account(args.account)
        jobs = jobs[:args.limit]
    else:
        jobs = db.get_recent_jobs(limit=args.limit)

    if not jobs:
        print("No jobs found")
        return 0

    if args.json_output or '--json' in sys.argv:
        output = [job.model_dump(exclude_none=True) for job in jobs]
        print(json.dumps(output, indent=2, default=str))
    else:
        # Get stats for summary
        stats = db.get_job_stats()

        for job in jobs:
            status_icon = {
                SchedulerJobStatus.SCHEDULED: '[S]',
                SchedulerJobStatus.QUEUED: '[Q]',
                SchedulerJobStatus.RUNNING: '[R]',
                SchedulerJobStatus.COMPLETED: '[C]',
                SchedulerJobStatus.FAILED: '[F]',
                SchedulerJobStatus.CANCELLED: '[X]',
            }.get(job.status, '[?]')

            scheduled_str = job.scheduled_time.strftime('%Y-%m-%d %H:%M:%S') if job.scheduled_time else 'N/A'

            print(f"{status_icon} {job.job_uuid[:8]} | {job.target_account} | "
                  f"{job.status.value} | {scheduled_str} | attempt: {job.attempt}")

    return 0


def cmd_schedule(args) -> int:
    """Schedule a new job.

    Args:
        args: Parsed arguments.
        config: Configuration instance.

    Returns:
        Exit code.
    """
    from .database import SchedulerDatabase
    from .models import SchedulerJob, SchedulerJobStatus

    # Parse scheduled time
    if args.scheduled_time:
        try:
            # Try ISO format first
            scheduled_time = datetime.fromisoformat(args.scheduled_time)
        except ValueError:
            # Try relative format (e.g., "+30m", "+2h", "+1d")
            import re
            match = re.match(r'\+(\d+)([smhd])', args.scheduled_time)
            if match:
                value = int(match.group(1))
                unit = match.group(2)
                now = datetime.now()
                if unit == 's':
                    from datetime import timedelta
                    scheduled_time = now + timedelta(seconds=value)
                elif unit == 'm':
                    from datetime import timedelta
                    scheduled_time = now + timedelta(minutes=value)
                elif unit == 'h':
                    from datetime import timedelta
                    scheduled_time = now + timedelta(hours=value)
                elif unit == 'd':
                    from datetime import timedelta
                    scheduled_time = now + timedelta(days=value)
            else:
                print(f"Invalid scheduled time format: {args.scheduled_time}", file=sys.stderr)
                return 1
    else:
        # Default to 5 minutes from now
        from datetime import timedelta
        scheduled_time = datetime.now() + timedelta(minutes=5)

    # Create job
    job = SchedulerJob(
        source_uuid=args.source_uuid,
        target_account=args.target_account,
        processed_path=args.video_path,
        caption=args.caption or "",
        hashtags=args.hashtags or [],
        scheduled_time=scheduled_time,
        max_retries=args.max_retries,
    )

    # Add to database
    db = SchedulerDatabase(str(args.db))

    try:
        job = db.add(job)
        print(f"Job scheduled: {job.job_uuid}")
        print(f"  Target Account: {job.target_account}")
        print(f"  Scheduled Time: {job.scheduled_time}")
        print(f"  Status: {job.status.value}")
        return 0
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1


def cmd_cancel(args) -> int:
    """Cancel a job.

    Args:
        args: Parsed arguments.

    Returns:
        Exit code.
    """
    from .database import SchedulerDatabase

    db = SchedulerDatabase(str(args.db))

    job = db.get_by_uuid(args.job_uuid)
    if not job:
        print(f"Job not found: {args.job_uuid}", file=sys.stderr)
        return 1

    if job.is_completed():
        print(f"Job already completed: {job.status}", file=sys.stderr)
        return 1

    job.mark_cancelled("Cancelled by scheduler CLI")
    db.update(job)

    print(f"Job cancelled: {args.job_uuid}")
    return 0


def cmd_process(args) -> int:
    """Process a queued job.

    Args:
        args: Parsed arguments.

    Returns:
        Exit code.
    """
    from .database import SchedulerDatabase
    from .scheduler_engine import SchedulerEngine

    db = SchedulerDatabase(str(args.db))

    job = db.get_by_uuid(args.job_uuid)
    if not job:
        print(f"Job not found: {args.job_uuid}", file=sys.stderr)
        return 1

    if job.status == SchedulerJobStatus.RUNNING:
        print(f"Job is already running", file=sys.stderr)
        return 1

    if job.is_completed():
        print(f"Job already completed: {job.status}", file=sys.stderr)
        return 1

    if job.scheduled_time > datetime.now():
        print(f"Job not yet due: {job.scheduled_time}", file=sys.stderr)
        return 1

    engine = SchedulerEngine(db_path=str(args.db))

    try:
        result = engine.process_queued_job(args.job_uuid)
        print(f"Job processed: {result.value}")
        return 0 if result == SchedulerJobResult.SUCCESS else 1
    except Exception as e:
        print(f"Error processing job: {e}", file=sys.stderr)
        return 1


def cmd_stats(args, config: SchedulerConfig) -> int:
    """Show scheduler statistics.

    Args:
        args: Parsed arguments.
        config: Configuration instance.

    Returns:
        Exit code.
    """
    from .database import SchedulerDatabase

    db = SchedulerDatabase(str(args.db))

    stats = db.get_job_stats()
    account_stats = db.get_account_stats()

    if args.json_output or '--json' in sys.argv:
        output = {
            **stats,
            'by_account': account_stats,
        }
        print(json.dumps(output, indent=2))
    else:
        print("Scheduler Statistics:")
        print(f"  Total Jobs: {sum(stats.values())}")
        print(f"  Scheduled: {stats.get('scheduled', 0)}")
        print(f"  Queued: {stats.get('queued', 0)}")
        print(f"  Running: {stats.get('running', 0)}")
        print(f"  Completed: {stats.get('completed', 0)}")
        print(f"  Failed: {stats.get('failed', 0)}")
        print(f"  Cancelled: {stats.get('cancelled', 0)}")
        print()
        print("Jobs by Account:")
        for account, count in sorted(account_stats.items(), key=lambda x: -x[1]):
            print(f"  {account}: {count}")

    return 0


def cmd_run(args) -> int:
    """Run the scheduler in foreground.

    Args:
        args: Parsed arguments.

    Returns:
        Exit code.
    """
    from .config import SchedulerQueueConfig
    from .database import SchedulerDatabase
    from .scheduler_engine import SchedulerEngine

    config = SchedulerConfig()
    config.queue.check_interval_seconds = args.check_interval

    logger = setup_logging(config.logging)
    logger.info("Starting scheduler")

    engine = SchedulerEngine(
        db_path=str(args.db),
        config=config,
        check_interval_seconds=args.check_interval,
    )

    try:
        engine.run()
        return 0
    except KeyboardInterrupt:
        print("\nScheduler stopped by user")
        return 0
    except Exception as e:
        logger.error(f"Scheduler error: {e}")
        return 1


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
    config = SchedulerConfig.load(getattr(args, 'config', None))

    # Store args with json_output for internal use
    if not hasattr(args, 'json_output'):
        args.json_output = '--json' in argv or getattr(args, 'json', False)

    if args.command == 'list':
        return cmd_list(args, config)
    elif args.command == 'schedule':
        return cmd_schedule(args)
    elif args.command == 'cancel':
        return cmd_cancel(args)
    elif args.command == 'process':
        return cmd_process(args)
    elif args.command == 'stats':
        return cmd_stats(args, config)
    elif args.command == 'run':
        return cmd_run(args)
    else:
        parser.print_help()
        return 0


if __name__ == '__main__':
    sys.exit(main())