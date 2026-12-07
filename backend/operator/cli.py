#!/usr/bin/env python3
"""Command-line interface for Instagram AI operator.

Provides a read-only operator CLI with subcommands for:
- accounts: Account status and health
- sources: Source video registrations
- jobs: Publishing job status
- schedule: Scheduled publishing jobs
- workflows: Integration pipeline workflows

Usage:
    python -m backend.operator [subcommand] [options]
"""

import argparse
import sqlite3
import json
from datetime import datetime
from pathlib import Path
from typing import Optional, Dict, Any, List

# Import read-only client classes from existing modules
from backend.accounts.account_service import AccountService
from backend.source_manager.source_registry import SourceRegistry
from backend.publishing.client import PublishingClient
from backend.scheduler.scheduler_client import SchedulerClient
from backend.integration.database import (
    list_workflows,
    get_workflow_stats,
    get_pending_workflows,
    get_approval_gates,
    get_approval_decisions,
    get_audit_chain,
    get_workflow,
)
from backend.integration.config import IntegrationConfig, DatabasePaths


def cmd_accounts(args: argparse.Namespace) -> int:
    """Show account status and health information."""
    db_path = Path(args.db_path) if args.db_path else Path("data/accounts.db")

    if not db_path.exists():
        print(f"Database not found: {db_path}")
        return 1

    try:
        service = AccountService(str(db_path))
    except Exception as e:
        print(f"Error initializing AccountService: {e}")
        return 1

    if args.account:
        # Show specific account
        accounts = []
        for acc in [args.account]:
            normalized = acc.lstrip('@').lower()
            try:
                account = service.get_account(normalized)
                if account:
                    accounts = [account]
                    break
            except Exception:
                pass

        if not accounts:
            print(f"Account '{args.account}' not found")
            return 1

        account = accounts[0]
        print(f"\nAccount: {account.handle}")
        print(f"  Instagram ID: {account.instagram_user_id or 'N/A'}")
        print(f"  Status: {account.account_status.value if hasattr(account.account_status, 'value') else account.account_status}")
        # Note: created_at is not available on AccountProfile (only on InstagramAccount internal model)

        # Health check (aggregate health, find this account's status)
        try:
            health = service.health_check()
            account_health = next((a for a in health.get('account_checks', []) if a['handle'] == account.handle), None)
            if account_health:
                print(f"  Health: {account_health.get('healthy', 'unknown')}")
            else:
                print(f"  Health: unknown")
        except Exception as e:
            print(f"  Health check failed: {e}")
    else:
        # List all active accounts
        accounts = service.list_active_accounts()

        if not accounts:
            print("No active accounts found")
            return 0

        print(f"\n{'Handle':<20} {'IG ID':<20} {'Status':<15} {'Health'}")
        print("-" * 70)

        # Get aggregate health check results
        health_results = {}
        try:
            health = service.health_check()
            for check in health.get('account_checks', []):
                health_results[check['handle']] = check.get('healthy', 'unknown')
        except Exception:
            health_results = {}

        for account in accounts:
            health_status = health_results.get(account.handle, 'unknown')
            ig_id = account.instagram_user_id or 'N/A'
            status = account.account_status.value if hasattr(account.account_status, 'value') else account.account_status
            print(f"{account.handle:<20} {ig_id:<20} {status:<15} {health_status}")

    return 0


def cmd_sources(args: argparse.Namespace) -> int:
    """Show source video registrations."""
    db_path = Path(args.db_path) if args.db_path else Path("data/source_manager.db")

    if not db_path.exists():
        print(f"Database not found: {db_path}")
        return 1

    try:
        registry = SourceRegistry(str(db_path))
    except Exception as e:
        print(f"Error initializing SourceRegistry: {e}")
        return 1

    sources = None

    if args.uuid:
        try:
            source = registry.get_by_uuid(args.uuid)
            if source:
                sources = [source]
            else:
                print(f"Source not found: {args.uuid}")
                return 1
        except Exception as e:
            print(f"Error finding source: {e}")
            return 1
    elif args.id:
        try:
            source = registry.get_by_id(int(args.id))
            if source:
                sources = [source]
            else:
                print(f"Source not found with id: {args.id}")
                return 1
        except Exception as e:
            print(f"Error finding source: {e}")
            return 1
    elif args.platform:
        try:
            sources = registry.list_by_platform(args.platform)
        except Exception as e:
            print(f"Error finding sources: {e}")
            return 1
    elif args.status:
        from backend.source_manager.models import RegistrationStatus
        try:
            sources = registry.list_by_status(args.status)
        except Exception as e:
            print(f"Error finding sources: {e}")
            return 1
    else:
        try:
            sources = registry.list_all()
        except Exception as e:
            print(f"Error listing sources: {e}")
            return 1

    if not sources:
        print("No sources found")
        return 0

    print(f"\n{'ID':<8} {'UUID':<36} {'Platform':<15} {'Status':<15} {'Published'}")
    print("-" * 85)

    for source in sources:
        status = source.acquisition_status.value if hasattr(source.acquisition_status, 'value') else str(source.acquisition_status)
        published = "Yes" if source.downloaded_at else "No"
        uuid_str = source.uuid if hasattr(source, 'uuid') else str(source)
        print(f"{(source.id or '-'):<8} {uuid_str[:36]:<36} {source.platform:<15} {status:<15} {published}")

    if args.show_details and sources:
        print("\nDetails:")
        for source in sources:
            print(f"\n  Source: {source.uuid}")
            print(f"    Platform: {source.platform}")
            print(f"    Status: {source.acquisition_status}")
            if hasattr(source, 'source_url') and source.source_url:
                print(f"    URL: {source.source_url}")
            if hasattr(source, 'original_duration') and source.original_duration:
                print(f"    Duration: {source.original_duration:.2f}s")
            if hasattr(source, 'technical_accessibility') and source.technical_accessibility:
                ta = source.technical_accessibility
                print(f"    Technical Access: {ta}")
            if hasattr(source, 'rights_status') and source.rights_status:
                print(f"    Rights Status: {source.rights_status}")
            if hasattr(source, 'download_permission') and source.download_permission:
                print(f"    Download Permission: {source.download_permission}")
            if hasattr(source, 'edit_permission') and source.edit_permission:
                print(f"    Edit Permission: {source.edit_permission}")
            if hasattr(source, 'publish_permission') and source.publish_permission:
                print(f"    Publish Permission: {source.publish_permission}")
            if hasattr(source, 'target_account') and source.target_account:
                print(f"    Target Account: {source.target_account}")
            if hasattr(source, 'published_at') and source.published_at:
                print(f"    Published At: {source.published_at}")
            if hasattr(source, 'created_at') and source.created_at:
                print(f"    Created: {source.created_at}")

    return 0


def _format_job(job: Any, job_type: str) -> Dict[str, Any]:
    """Format a job for display."""
    result = {
        'id': getattr(job, 'job_uuid', None) or getattr(job, 'id', None) or getattr(job, 'uuid', None),
        'source': getattr(job, 'source_uuid', None),
        'target': getattr(job, 'target_account', None),
        'status': getattr(job, 'status', None),
        'scheduled': getattr(job, 'scheduled_time', None),
    }

    # Handle status enum
    if hasattr(result['status'], 'value'):
        result['status'] = result['status'].value

    if result['scheduled']:
        if hasattr(result['scheduled'], 'strftime'):
            result['scheduled'] = result['scheduled'].strftime('%Y-%m-%d %H:%M:%S')

    return result


def cmd_jobs(args: argparse.Namespace) -> int:
    """Show publishing job status."""
    db_path = Path(args.db_path) if args.db_path else Path("data/publishing.db")

    if not db_path.exists():
        print(f"Database not found: {db_path}")
        return 1

    try:
        client = PublishingClient(str(db_path))
    except Exception as e:
        print(f"Error initializing PublishingClient: {e}")
        return 1

    jobs = None

    if args.job_id:
        # Get by UUID (not by integer ID)
        try:
            job = client.get_job(args.job_id)
            if job:
                jobs = [job]
            else:
                print(f"Job not found: {args.job_id}")
                return 1
        except Exception as e:
            print(f"Error finding job: {e}")
            return 1
    elif args.source:
        jobs = client.get_jobs_by_source(args.source)
    elif args.target:
        jobs = client.get_jobs_by_target_account(args.target)
    elif args.status:
        from backend.publishing.models import JobStatus
        try:
            jobs = client.get_jobs_by_status([JobStatus(args.status)])
        except Exception as e:
            print(f"Error finding jobs: {e}")
            return 1
    elif args.recent:
        jobs = client.get_recent_jobs(limit=args.recent)
    elif args.pending:
        jobs = client.get_pending_jobs()
    elif args.completed:
        jobs = client.get_completed_jobs(limit=args.completed)
    elif args.stats:
        stats = client.get_job_stats()
        print("\nPublishing Job Statistics:")
        print(f"  Total: {stats.get('total', 0)}")
        print(f"  By Status:")
        for status, count in stats.get('by_status', {}).items():
            print(f"    {status}: {count}")
        print(f"  By Target Account:")
        for account, count in stats.get('by_target_account', {}).items():
            print(f"    @{account}: {count}")
        return 0
    else:
        jobs = client.get_recent_jobs(limit=args.limit)

    if not jobs:
        print("No publishing jobs found")
        return 0

    print(f"\n{'Job ID':<40} {'Source':<36} {'Target':<20} {'Status':<15} {'Created'}")
    print("-" * 120)

    for job in jobs:
        job_info = _format_job(job, 'publishing')
        created = job_info.get('created_at')
        if created and hasattr(created, 'strftime'):
            created = created.strftime('%Y-%m-%d')
        print(f"{job_info['id'][:40]:<40} {(job_info['source'] or '-')[:36]:<36} {str(job_info['target']):<20} {str(job_info['status']):<15} {created}")

    return 0


def cmd_schedule(args: argparse.Namespace) -> int:
    """Show scheduled publishing jobs."""
    db_path = Path(args.db_path) if args.db_path else Path("data/scheduler.db")

    if not db_path.exists():
        print(f"Database not found: {db_path}")
        return 1

    try:
        client = SchedulerClient(str(db_path))
    except Exception as e:
        print(f"Error initializing SchedulerClient: {e}")
        return 1

    jobs = None

    if args.job_uuid:
        job = client.get_job(args.job_uuid)
        if job:
            jobs = [job]
        else:
            print(f"Job not found: {args.job_uuid}")
            return 1
    elif args.account:
        jobs = client.get_jobs_by_target_account(args.account)
    elif args.status:
        from backend.scheduler.models import SchedulerJobStatus
        try:
            jobs = client.get_jobs_by_status([SchedulerJobStatus(args.status)])
        except Exception as e:
            print(f"Error finding jobs: {e}")
            return 1
    elif args.pending:
        jobs = client.get_pending_jobs()
    elif args.due:
        jobs = client.get_due_jobs(limit=args.due)
    elif args.stats:
        stats = client.get_job_stats()
        print("\nScheduler Job Statistics:")
        print(f"  Total: {stats.get('total', 0)}")
        print(f"  By Status:")
        for status, count in stats.items():
            print(f"    {status}: {count}")
        account_stats = client.get_account_stats()
        print(f"  By Target Account:")
        for account, count in account_stats.items():
            print(f"    @{account}: {count}")
        return 0
    else:
        jobs = client.get_all_jobs(limit=args.limit)

    if not jobs:
        print("No scheduled jobs found")
        return 0

    print(f"\n{'Job UUID':<36} {'Source':<36} {'Target':<20} {'Status':<15} {'Scheduled'}")
    print("-" * 120)

    for job in jobs:
        job_info = {}
        if hasattr(job, 'job_uuid'):
            job_info['uuid'] = job.job_uuid
        if hasattr(job, 'source_uuid'):
            job_info['source'] = job.source_uuid
        if hasattr(job, 'target_account'):
            job_info['target'] = job.target_account
        if hasattr(job, 'status'):
            job_info['status'] = str(job.status)
        if hasattr(job, 'scheduled_time'):
            job_info['scheduled'] = job.scheduled_time.strftime('%Y-%m-%d %H:%M:%S') if job.scheduled_time else 'N/A'

        print(f"{job_info.get('uuid', 'N/A'):<36} {job_info.get('source', 'N/A'):<36} {str(job_info.get('target', 'N/A')):<20} {job_info.get('status', 'N/A'):<15} {job_info.get('scheduled', 'N/A')}")

    return 0


def cmd_workflows(args: argparse.Namespace) -> int:
    """Show integration pipeline workflows."""
    # Create config with custom db_path if provided
    if args.db_path:
        db_path = Path(args.db_path)
        if not db_path.exists():
            print(f"Database not found: {db_path}")
            return 1
        config = IntegrationConfig(
            database_paths=DatabasePaths(integration=str(db_path))
        )
    else:
        config = None
        db_path = Path("data/integration.db")
        if not db_path.exists():
            print(f"Database not found: {db_path}")
            return 1

    if args.stats:
        stats = get_workflow_stats(config=config)
        print("\nIntegration Workflow Statistics:")
        print(f"  Total: {stats.get('total', 0)}")
        print(f"  By State:")
        for state, count in stats.get('by_state', {}).items():
            print(f"    {state}: {count}")
        print(f"  By Status:")
        for status, count in stats.get('by_status', {}).items():
            print(f"    {status}: {count}")
        print(f"  By Test Mode:")
        for test_mode, count in stats.get('by_test_mode', {}).items():
            print(f"    Test: {count}")
        return 0

    # Get workflows based on filters
    workflows = None

    if args.workflow_id:
        workflow = get_workflow(args.workflow_id, config=config)
        if workflow:
            workflows = [workflow]
        else:
            print(f"Workflow not found: {args.workflow_id}")
            return 1
    elif args.state:
        from backend.integration.models import IntegrationState
        try:
            workflows = list_workflows(state=IntegrationState(args.state), config=config)
        except Exception as e:
            print(f"Error finding workflows: {e}")
            return 1
    elif args.status:
        from backend.integration.models import WorkflowStatus
        try:
            workflows = list_workflows(status=WorkflowStatus(args.status), config=config)
        except Exception as e:
            print(f"Error finding workflows: {e}")
            return 1
    elif args.target:
        workflows = list_workflows(target_account=args.target, config=config)
    elif args.pending:
        workflows = get_pending_workflows(config=config)
    elif args.test_mode:
        test_mode_bool = args.test_mode.lower() in ('true', '1', 'yes')
        workflows = list_workflows(test_mode=test_mode_bool, config=config)
    else:
        workflows = list_workflows(limit=args.limit, config=config)

    if not workflows:
        print("No workflows found")
        return 0

    print(f"\n{'Workflow ID':<36} {'State':<20} {'Status':<15} {'Target':<20} {'Created'}")
    print("-" * 115)

    for wf in workflows:
        state = wf.state.value if hasattr(wf.state, 'value') else str(wf.state)
        status = wf.status.value if hasattr(wf.status, 'value') else str(wf.status)
        created = wf.created_at.strftime('%Y-%m-%d %H:%M:%S') if wf.created_at else 'N/A'
        print(f"{wf.workflow_id[:36]:<36} {state:<20} {status:<15} {wf.target_account:<20} {created}")

    if args.show_gates or args.show_audit:
        print("\nApproval Gates and Audit:")
        for wf in workflows:
            print(f"\n  Workflow: {wf.workflow_id}")
            if args.show_gates:
                workflow_db_id = getattr(wf, 'id', None) or getattr(wf, '_internal_id', None)
                gates = get_approval_gates(workflow_db_id, config=config) if workflow_db_id else []
                print(f"    Gates: {len(gates)}")
                for i, gate in enumerate(gates):
                    print(f"      [{i}] {gate.gate_type}: {gate.decision}")
                    if args.show_audit:
                        decisions = get_approval_decisions(workflow_db_id, config=config) if workflow_db_id else []
                        for d in decisions:
                            print(f"        - {d.get('decided_by')}: {d.get('decision')} at {d.get('decided_at')}")

                        audit = get_audit_chain(workflow_db_id, config=config) if workflow_db_id else []
                        print(f"      Audit entries: {len(audit)}")
            elif args.show_audit:
                workflow_db_id = getattr(wf, 'id', None) or getattr(wf, '_internal_id', None)
                audit = get_audit_chain(workflow_db_id, config=config) if workflow_db_id else []
                print(f"    Audit entries: {len(audit)}")
                for entry in audit[:5]:  # Show first 5
                    event_type = entry.get('event_type', 'N/A')
                    created_at = entry.get('created_at', 'N/A')
                    print(f"      - {event_type} at {created_at}")
                if len(audit) > 5:
                    print(f"      ... and {len(audit) - 5} more")

    return 0


def create_parser() -> argparse.ArgumentParser:
    """Create the argument parser for the operator CLI."""
    parser = argparse.ArgumentParser(
        prog='operator',
        description='Read-only operator CLI for Instagram AI system',
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )

    parser.add_argument(
        '--db-path', '-d',
        help='Path to SQLite database (overrides default paths)',
    )

    subparsers = parser.add_subparsers(dest='command', help='Available commands')

    # accounts subcommand
    accounts_parser = subparsers.add_parser(
        'accounts',
        help='Show account status and health'
    )
    accounts_parser.add_argument(
        '--account', '-a',
        help='Show details for a specific account'
    )
    accounts_parser.add_argument(
        '--db-path',
        help='Path to accounts database'
    )
    accounts_parser.set_defaults(func=cmd_accounts)

    # sources subcommand
    sources_parser = subparsers.add_parser(
        'sources',
        help='Show source video registrations'
    )
    sources_parser.add_argument(
        '--uuid', '-u',
        help='Get source by UUID'
    )
    sources_parser.add_argument(
        '--id', '-i',
        type=int,
        help='Get source by database ID'
    )
    sources_parser.add_argument(
        '--platform', '-p',
        help='Filter by platform (youtube, vimeo, tiktok, etc.)'
    )
    sources_parser.add_argument(
        '--status', '-s',
        help='Filter by registration status'
    )
    sources_parser.add_argument(
        '--limit', '-l',
        type=int,
        default=100,
        help='Maximum number of results (default: 100)'
    )
    sources_parser.add_argument(
        '--show-details',
        action='store_true',
        help='Show detailed information for each source'
    )
    sources_parser.add_argument(
        '--db-path',
        help='Path to source_manager database'
    )
    sources_parser.set_defaults(func=cmd_sources)

    # jobs subcommand
    jobs_parser = subparsers.add_parser(
        'jobs',
        help='Show publishing job status'
    )
    jobs_parser.add_argument(
        '--job-id', '-j',
        help='Get job by UUID (accepts UUID string)'
    )
    jobs_parser.add_argument(
        '--source',
        help='Filter by source UUID'
    )
    jobs_parser.add_argument(
        '--target', '-t',
        help='Filter by target account'
    )
    jobs_parser.add_argument(
        '--status', '-s',
        help='Filter by job status'
    )
    jobs_parser.add_argument(
        '--recent', '-r',
        type=int,
        help='Show N most recent jobs'
    )
    jobs_parser.add_argument(
        '--pending',
        action='store_true',
        help='Show pending jobs'
    )
    jobs_parser.add_argument(
        '--completed',
        type=int,
        help='Show N most recent completed jobs'
    )
    jobs_parser.add_argument(
        '--stats',
        action='store_true',
        help='Show job statistics'
    )
    jobs_parser.add_argument(
        '--limit', '-l',
        type=int,
        default=50,
        help='Maximum number of results (default: 50)'
    )
    jobs_parser.add_argument(
        '--db-path',
        help='Path to publishing database'
    )
    jobs_parser.set_defaults(func=cmd_jobs)

    # schedule subcommand
    schedule_parser = subparsers.add_parser(
        'schedule',
        help='Show scheduled publishing jobs'
    )
    schedule_parser.add_argument(
        '--job-uuid',
        help='Get specific job by UUID'
    )
    schedule_parser.add_argument(
        '--account', '-a',
        help='Filter by target account'
    )
    schedule_parser.add_argument(
        '--status', '-s',
        help='Filter by job status'
    )
    schedule_parser.add_argument(
        '--pending',
        action='store_true',
        help='Show pending jobs'
    )
    schedule_parser.add_argument(
        '--due', '-n',
        type=int,
        help='Show N due jobs'
    )
    schedule_parser.add_argument(
        '--stats',
        action='store_true',
        help='Show job statistics'
    )
    schedule_parser.add_argument(
        '--limit', '-l',
        type=int,
        default=50,
        help='Maximum number of results (default: 50)'
    )
    schedule_parser.add_argument(
        '--db-path',
        help='Path to scheduler database'
    )
    schedule_parser.set_defaults(func=cmd_schedule)

    # workflows subcommand
    workflows_parser = subparsers.add_parser(
        'workflows',
        help='Show integration pipeline workflows'
    )
    workflows_parser.add_argument(
        '--workflow-id', '-w',
        help='Get specific workflow by ID'
    )
    workflows_parser.add_argument(
        '--state', '-s',
        help='Filter by workflow state'
    )
    workflows_parser.add_argument(
        '--status',
        help='Filter by workflow status'
    )
    workflows_parser.add_argument(
        '--target', '-t',
        help='Filter by target account'
    )
    workflows_parser.add_argument(
        '--pending',
        action='store_true',
        help='Show pending workflows'
    )
    workflows_parser.add_argument(
        '--test-mode',
        choices=['true', 'false', '1', '0', 'yes', 'no'],
        help='Filter by test mode'
    )
    workflows_parser.add_argument(
        '--show-gates',
        action='store_true',
        help='Show approval gates for each workflow'
    )
    workflows_parser.add_argument(
        '--show-audit',
        action='store_true',
        help='Show audit chain entries'
    )
    workflows_parser.add_argument(
        '--stats',
        action='store_true',
        help='Show workflow statistics'
    )
    workflows_parser.add_argument(
        '--limit', '-l',
        type=int,
        default=50,
        help='Maximum number of results (default: 50)'
    )
    workflows_parser.add_argument(
        '--db-path',
        help='Path to integration database'
    )
    workflows_parser.set_defaults(func=cmd_workflows)

    return parser


def main(args: Optional[List[str]] = None) -> int:
    """Main entry point for the operator CLI."""
    parser = create_parser()
    parsed = parser.parse_args(args)

    if not parsed.command:
        parser.print_help()
        return 0

    if hasattr(parsed, 'func'):
        return parsed.func(parsed)

    return 0


if __name__ == '__main__':
    exit(main())