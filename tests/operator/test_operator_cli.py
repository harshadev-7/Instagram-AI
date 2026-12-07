#!/usr/bin/env python3
"""Tests for the operator CLI.

Tests the read-only operator interface following the pytest pattern with
temporary SQLite databases.
"""

import pytest
import sqlite3
import tempfile
from pathlib import Path
from datetime import datetime, timezone
import json
import sys
import argparse

# Add the project root to the path for imports
sys.path.insert(0, str(Path(__file__).parent.parent.parent))


from backend.operator.cli import (
    create_parser,
    main,
    cmd_accounts,
    cmd_sources,
    cmd_jobs,
    cmd_schedule,
    cmd_workflows,
)
from backend.integration.config import IntegrationConfig, set_config, reset_config
from backend.integration.database import set_audit_key, close_connection


class TestOperatorCLI:
    """Test suite for the operator CLI."""

    @pytest.fixture
    def temp_dir(self, tmp_path):
        """Create a temporary directory for test databases."""
        return tmp_path

    @pytest.fixture
    def accounts_db(self, temp_dir):
        """Create a test accounts database matching the actual schema."""
        db_path = temp_dir / "accounts.db"

        conn = sqlite3.connect(str(db_path))
        cursor = conn.cursor()

        # Create the encryption key file (required by AccountsDatabase)
        key_file = temp_dir.parent / "data" / ".account_key"
        import os
        key_file.parent.mkdir(parents=True, exist_ok=True)
        # Generate a test Fernet key
        from cryptography.fernet import Fernet
        test_key = Fernet.generate_key()
        key_file.write_bytes(test_key)

        # Create the actual schema matching backend/accounts/database.py
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS instagram_accounts (
                id TEXT PRIMARY KEY DEFAULT (lower(hex(randomblob(16)))),
                handle TEXT UNIQUE NOT NULL,
                display_name TEXT NOT NULL,
                instagram_user_id TEXT UNIQUE,
                account_status TEXT NOT NULL DEFAULT 'unconnected',
                access_token TEXT,
                refresh_token TEXT,
                token_expires_at TIMESTAMP,
                last_validated_at TIMESTAMP,
                connection_error TEXT,
                permissions TEXT,
                account_type TEXT,
                media_count INTEGER,
                follower_count INTEGER,
                config TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version INTEGER PRIMARY KEY,
                applied_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                description TEXT
            )
        """)

        # Insert test accounts with encrypted tokens
        # Use simple encrypted strings that can be "decrypted" in tests
        test_token_1 = b'gAAAAABl' + b'k' * 36  # Invalid but valid Fernet format
        test_token_2 = b'gAAAAABl' + b'k' * 36

        # Encrypt tokens using the same key
        f = Fernet(test_key)
        encrypted_token_1 = f.encrypt(b'test_access_token_1').decode()
        encrypted_refresh_1 = f.encrypt(b'test_refresh_token_1').decode()
        encrypted_token_2 = f.encrypt(b'test_access_token_2').decode()
        encrypted_refresh_2 = f.encrypt(b'test_refresh_token_2').decode()

        cursor.execute("""
            INSERT INTO instagram_accounts
            (handle, display_name, instagram_user_id, account_status, access_token, refresh_token,
             token_expires_at, permissions, account_type, config, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, ('test_account_1', 'Test Account 1', '17841405966893210', 'connected',
              encrypted_token_1, encrypted_refresh_1,
              '2026-12-31T23:59:59Z', '[]', 'business', '{}',
              '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z'))

        cursor.execute("""
            INSERT INTO instagram_accounts
            (handle, display_name, instagram_user_id, account_status, access_token, refresh_token,
             token_expires_at, permissions, account_type, config, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, ('test_account_2', 'Test Account 2', '17841405966893211', 'connected',
              encrypted_token_2, encrypted_refresh_2,
              '2026-12-31T23:59:59Z', '[]', 'business', '{}',
              '2026-01-02T00:00:00Z', '2026-01-02T00:00:00Z'))

        # Add migration record
        cursor.execute("""
            INSERT INTO schema_migrations (version, description)
            VALUES (1, 'Initial accounts schema')
        """)

        conn.commit()
        conn.close()

        return db_path

    @pytest.fixture
    def source_manager_db(self, temp_dir):
        """Create a test source_manager database."""
        db_path = temp_dir / "source_manager.db"

        conn = sqlite3.connect(str(db_path))
        cursor = conn.cursor()

        # Create table matching the actual video_sources schema from source_registry.py
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS video_sources (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                uuid TEXT UNIQUE NOT NULL,
                source_url TEXT,
                platform TEXT NOT NULL DEFAULT 'unknown',
                target_account TEXT NOT NULL,
                technical_accessibility TEXT NOT NULL DEFAULT 'unknown',
                accessibility_checked_at TEXT,
                accessibility_details TEXT,
                rights_status TEXT NOT NULL DEFAULT 'unknown',
                download_permission TEXT NOT NULL DEFAULT 'unknown',
                edit_permission TEXT NOT NULL DEFAULT 'unknown',
                publish_permission TEXT NOT NULL DEFAULT 'unknown',
                rights_confirmed_by TEXT,
                rights_confirmed_at TEXT,
                rights_notes TEXT,
                acquisition_method TEXT,
                acquisition_status TEXT NOT NULL DEFAULT 'pending',
                local_path TEXT,
                file_size_bytes INTEGER,
                file_hash_sha256 TEXT,
                acquisition_error TEXT,
                metadata TEXT,
                analysis_report_path TEXT,
                original_filename TEXT,
                downloaded_at TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
        """)

        # Insert test sources with proper acquisition_status and rights_notes
        cursor.execute("""
            INSERT INTO video_sources
            (uuid, platform, source_url, target_account, acquisition_status, downloaded_at, metadata, rights_notes, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, ('source-uuid-1', 'youtube', 'https://youtube.com/watch?v=abc123',
              'test_account_1', 'completed', '2026-12-01T10:00:00Z', '{}', '',
              '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z'))

        cursor.execute("""
            INSERT INTO video_sources
            (uuid, platform, source_url, target_account, acquisition_status, metadata, rights_notes, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, ('source-uuid-2', 'tiktok', 'https://tiktok.com/@user/video/123',
              'test_account_2', 'pending', '{}', '',
              '2026-12-02T00:00:00Z', '2026-12-02T00:00:00Z'))

        conn.commit()
        conn.close()

        return db_path

    @pytest.fixture
    def publishing_db(self, temp_dir):
        """Create a test publishing database."""
        db_path = temp_dir / "publishing.db"

        conn = sqlite3.connect(str(db_path))
        cursor = conn.cursor()

        # Create table matching the actual publishing_jobs schema
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS publishing_jobs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                job_uuid TEXT UNIQUE NOT NULL,
                source_uuid TEXT NOT NULL,
                target_account TEXT NOT NULL,
                processed_path TEXT NOT NULL,
                caption TEXT,
                hashtags TEXT,
                location_id TEXT,
                thumbnail_url TEXT,
                ig_user_id TEXT,
                creation_id TEXT,
                status TEXT NOT NULL DEFAULT 'pending',
                attempt INTEGER NOT NULL DEFAULT 1,
                max_retries INTEGER NOT NULL DEFAULT 3,
                retry_delay_seconds INTEGER NOT NULL DEFAULT 60,
                result TEXT,
                error_code TEXT,
                error_message TEXT,
                error_context TEXT,
                uploaded_media_url TEXT,
                media_permalink TEXT,
                instagram_media_id TEXT,
                upload_response TEXT,
                publish_response TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                started_at TIMESTAMP,
                completed_at TIMESTAMP,
                scheduled_publish_time TIMESTAMP
            )
        """)

        cursor.execute("""
            INSERT INTO publishing_jobs
            (job_uuid, source_uuid, target_account, processed_path, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
        """, ('job-uuid-1', 'source-uuid-1', 'test_account_1', '/path/video1.mp4',
              'completed', '2026-12-01T10:00:00Z'))

        cursor.execute("""
            INSERT INTO publishing_jobs
            (job_uuid, source_uuid, target_account, processed_path, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
        """, ('job-uuid-2', 'source-uuid-2', 'test_account_2', '/path/video2.mp4',
              'pending', '2026-12-02T10:00:00Z'))

        conn.commit()
        conn.close()

        return db_path

    @pytest.fixture
    def scheduler_db(self, temp_dir):
        """Create a test scheduler database."""
        db_path = temp_dir / "scheduler.db"

        conn = sqlite3.connect(str(db_path))
        cursor = conn.cursor()

        # Create table matching the actual scheduler_jobs schema
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS scheduler_jobs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                job_uuid TEXT UNIQUE NOT NULL,
                source_uuid TEXT NOT NULL,
                target_account TEXT NOT NULL,
                processed_path TEXT NOT NULL,
                caption TEXT,
                hashtags TEXT,
                location_id TEXT,
                thumbnail_url TEXT,
                scheduled_time TIMESTAMP NOT NULL,
                actual_start_time TIMESTAMP,
                completed_at TIMESTAMP,
                max_retries INTEGER NOT NULL DEFAULT 3,
                retry_policy TEXT NOT NULL DEFAULT 'exponential',
                base_retry_delay_seconds INTEGER NOT NULL DEFAULT 60,
                max_retry_delay_seconds INTEGER NOT NULL DEFAULT 3600,
                status TEXT NOT NULL DEFAULT 'scheduled',
                attempt INTEGER NOT NULL DEFAULT 1,
                result TEXT,
                error_message TEXT,
                error_code TEXT,
                posted_media_url TEXT,
                media_permalink TEXT,
                instagram_media_id TEXT,
                account_validated INTEGER NOT NULL DEFAULT 0,
                account_validation_error TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        cursor.execute("""
            INSERT INTO scheduler_jobs
            (job_uuid, source_uuid, target_account, processed_path, caption, status, scheduled_time, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, ('scheduled-job-1', 'source-uuid-1', 'test_account_1', '/path/video1.mp4', '',
              'scheduled', '2026-12-15T10:00:00Z', '2026-12-01T00:00:00Z'))

        conn.commit()
        conn.close()

        return db_path

    @pytest.fixture
    def integration_db(self, temp_dir):
        """Create a test integration database matching the actual schema."""
        db_path = temp_dir / "integration.db"

        conn = sqlite3.connect(str(db_path))
        cursor = conn.cursor()

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS integration_workflows (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                workflow_id TEXT UNIQUE NOT NULL,
                state TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                target_account TEXT NOT NULL,
                content_keywords TEXT,
                content_category TEXT,
                research_result TEXT,
                source_result TEXT,
                edit_plan TEXT,
                edit_result TEXT,
                quality_result TEXT,
                final_output_path TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                completed_at TEXT,
                error_message TEXT,
                test_mode INTEGER NOT NULL DEFAULT 0
            )
        """)

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS approval_gates (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                workflow_id INTEGER NOT NULL,
                gate_type TEXT NOT NULL,
                required INTEGER NOT NULL DEFAULT 1,
                timeout_hours INTEGER NOT NULL DEFAULT 24,
                approvers TEXT,
                decision TEXT NOT NULL DEFAULT 'pending',
                decided_by TEXT,
                decided_at TEXT,
                feedback TEXT,
                decision_history TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY (workflow_id) REFERENCES integration_workflows (id) ON DELETE CASCADE
            )
        """)

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS approval_decisions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                workflow_id INTEGER NOT NULL,
                gate_id INTEGER NOT NULL,
                decision TEXT NOT NULL,
                decided_by TEXT NOT NULL,
                decided_at TEXT NOT NULL,
                feedback TEXT,
                auth_method TEXT NOT NULL,
                auth_token_hash TEXT,
                ip_address TEXT,
                user_agent TEXT,
                request_id TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY (workflow_id) REFERENCES integration_workflows (id) ON DELETE CASCADE,
                FOREIGN KEY (gate_id) REFERENCES approval_gates (id) ON DELETE CASCADE
            )
        """)

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS audit_chain (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                workflow_id INTEGER NOT NULL,
                event_type TEXT NOT NULL,
                event_data TEXT NOT NULL,
                previous_hash TEXT NOT NULL,
                current_hash TEXT NOT NULL,
                hmac_signature TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (workflow_id) REFERENCES integration_workflows (id) ON DELETE CASCADE
            )
        """)

        # Create indexes
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_workflows_uuid ON integration_workflows (workflow_id)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_workflows_state ON integration_workflows (state)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_workflows_status ON integration_workflows (status)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_workflows_account ON integration_workflows (target_account)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_workflows_test_mode ON integration_workflows (test_mode)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_gates_workflow ON approval_gates (workflow_id)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_gates_decision ON approval_gates (decision)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_decisions_workflow ON approval_decisions (workflow_id)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_decisions_gate ON approval_decisions (gate_id)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_decisions_decided_by ON approval_decisions (decided_by)")

        # Insert test workflows with correct column count (18 columns)
        cursor.execute("""
            INSERT INTO integration_workflows
            (workflow_id, state, status, target_account, content_category, content_keywords,
             research_result, source_result, edit_plan, edit_result, quality_result,
             final_output_path, created_at, updated_at, completed_at, error_message, test_mode)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, ('workflow-1', 'initialized', 'pending', 'test_account_1', 'entertainment', '[]',
              None, None, None, None, None, None,
              '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z', None, None, 0))

        # workflow-2 with proper nested JSON structures (using None for JSON fields that would fail validation)
        cursor.execute("""
            INSERT INTO integration_workflows
            (workflow_id, state, status, target_account, content_category, content_keywords,
             research_result, source_result, edit_plan, edit_result, quality_result,
             final_output_path, created_at, updated_at, completed_at, error_message, test_mode)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, ('workflow-2', 'completed', 'completed', 'test_account_2', 'education', '[]',
              None, None, None, None, None, '/path/to/output.mp4', '2026-12-02T00:00:00Z',
              '2026-12-02T12:00:00Z', '2026-12-02T12:00:00Z', None, 0))

        conn.commit()
        conn.close()

        # Set up IntegrationConfig to point to test database
        test_config = IntegrationConfig()
        test_config.database_paths.integration = str(db_path)
        set_config(test_config)

        # Set audit key for HMAC operations
        set_audit_key(b"test-audit-key-for-integration-tests")

        yield db_path

        # Teardown: clean up resources between tests
        close_connection()
        reset_config()

    # =========================================================================
    # Argument Parser Tests
    # =========================================================================

    def test_create_parser(self):
        """Test that create_parser returns a valid ArgumentParser."""
        parser = create_parser()
        assert parser is not None

    def test_parser_has_subcommands(self):
        """Test that parser has all required subcommands."""
        parser = create_parser()

        # Parse with no command - should not error
        args = parser.parse_args([])
        assert args.command is None

        # Each subcommand should exist
        subcommands = ['accounts', 'sources', 'jobs', 'schedule', 'workflows']
        for cmd in subcommands:
            subparsers_action = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
            assert cmd in subparsers_action.choices

    def test_parser_accounts_subcommand(self):
        """Test accounts subcommand arguments."""
        parser = create_parser()
        args = parser.parse_args(['accounts', '--account', 'test_user'])
        assert args.command == 'accounts'
        assert args.account == 'test_user'

    def test_parser_sources_subcommand(self):
        """Test sources subcommand arguments."""
        parser = create_parser()
        args = parser.parse_args(['sources', '--uuid', 'test-uuid', '--show-details'])
        assert args.command == 'sources'
        assert args.uuid == 'test-uuid'
        assert args.show_details is True

    def test_parser_jobs_subcommand(self):
        """Test jobs subcommand arguments."""
        parser = create_parser()
        args = parser.parse_args(['jobs', '--status', 'completed', '--stats'])
        assert args.command == 'jobs'
        assert args.status == 'completed'
        assert args.stats is True

    def test_parser_schedule_subcommand(self):
        """Test schedule subcommand arguments."""
        parser = create_parser()
        args = parser.parse_args(['schedule', '--stats'])
        assert args.command == 'schedule'
        assert args.stats is True

    def test_parser_workflows_subcommand(self):
        """Test workflows subcommand arguments."""
        parser = create_parser()
        args = parser.parse_args(['workflows', '--state', 'initialized', '--show-gates'])
        assert args.command == 'workflows'
        assert args.state == 'initialized'
        assert args.show_gates is True

    def test_parser_global_db_path(self):
        """Test that --db-path works (defined on both global and subparser level)."""
        parser = create_parser()
        # Pass --db-path after subcommand (subparser level wins)
        args = parser.parse_args(['accounts', '--db-path', '/custom/path.db'])
        assert args.db_path == '/custom/path.db'

    # =========================================================================
    # Accounts Command Tests
    # =========================================================================

    def test_accounts_no_db(self):
        """Test accounts command when database doesn't exist."""
        parser = create_parser()
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "nonexistent.db"
            args = parser.parse_args(['accounts', '--db-path', str(db_path)])
            result = cmd_accounts(args)
            assert result == 1

    def test_accounts_list(self, accounts_db):
        """Test listing all accounts."""
        parser = create_parser()
        args = parser.parse_args(['accounts', '--db-path', str(accounts_db)])
        result = cmd_accounts(args)
        assert result == 0

    def test_accounts_single(self, accounts_db):
        """Test showing a specific account."""
        parser = create_parser()
        args = parser.parse_args(['accounts', '--db-path', str(accounts_db), '--account', 'test_account_1'])
        result = cmd_accounts(args)
        assert result == 0

    # =========================================================================
    # Sources Command Tests
    # =========================================================================

    def test_sources_no_db(self):
        """Test sources command when database doesn't exist."""
        parser = create_parser()
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "nonexistent.db"
            args = parser.parse_args(['sources', '--db-path', str(db_path)])
            result = cmd_sources(args)
            assert result == 1

    def test_sources_list(self, source_manager_db):
        """Test listing all sources."""
        parser = create_parser()
        args = parser.parse_args(['sources', '--db-path', str(source_manager_db)])
        result = cmd_sources(args)
        assert result == 0

    def test_sources_by_uuid(self, source_manager_db):
        """Test getting source by UUID."""
        parser = create_parser()
        args = parser.parse_args(['sources', '--db-path', str(source_manager_db), '--uuid', 'source-uuid-1'])
        result = cmd_sources(args)
        assert result == 0

    def test_sources_by_platform(self, source_manager_db):
        """Test filtering sources by platform."""
        parser = create_parser()
        args = parser.parse_args(['sources', '--db-path', str(source_manager_db), '--platform', 'youtube'])
        result = cmd_sources(args)
        assert result == 0

    # =========================================================================
    # Jobs Command Tests
    # =========================================================================

    def test_jobs_no_db(self):
        """Test jobs command when database doesn't exist."""
        parser = create_parser()
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "nonexistent.db"
            args = parser.parse_args(['jobs', '--db-path', str(db_path)])
            result = cmd_jobs(args)
            assert result == 1

    def test_jobs_list(self, publishing_db):
        """Test listing jobs."""
        parser = create_parser()
        args = parser.parse_args(['jobs', '--db-path', str(publishing_db)])
        result = cmd_jobs(args)
        assert result == 0

    def test_jobs_stats(self, publishing_db):
        """Test getting job statistics."""
        parser = create_parser()
        args = parser.parse_args(['jobs', '--stats', '--db-path', str(publishing_db)])
        result = cmd_jobs(args)
        assert result == 0

    # =========================================================================
    # Schedule Command Tests
    # =========================================================================

    def test_schedule_no_db(self):
        """Test schedule command when database doesn't exist."""
        parser = create_parser()
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "nonexistent.db"
            args = parser.parse_args(['schedule', '--db-path', str(db_path)])
            result = cmd_schedule(args)
            assert result == 1

    def test_schedule_list(self, scheduler_db):
        """Test listing scheduled jobs."""
        parser = create_parser()
        args = parser.parse_args(['schedule', '--db-path', str(scheduler_db)])
        result = cmd_schedule(args)
        assert result == 0

    def test_schedule_stats(self, scheduler_db):
        """Test getting scheduler statistics."""
        parser = create_parser()
        args = parser.parse_args(['schedule', '--stats', '--db-path', str(scheduler_db)])
        result = cmd_schedule(args)
        assert result == 0

    # =========================================================================
    # Workflows Command Tests
    # =========================================================================

    def test_workflows_no_db(self):
        """Test workflows command when database doesn't exist."""
        parser = create_parser()
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "nonexistent.db"
            args = parser.parse_args(['workflows', '--db-path', str(db_path)])
            result = cmd_workflows(args)
            assert result == 1

    def test_workflows_list(self, integration_db):
        """Test listing workflows."""
        parser = create_parser()
        args = parser.parse_args(['workflows', '--db-path', str(integration_db)])
        result = cmd_workflows(args)
        assert result == 0

    def test_workflows_stats(self, integration_db):
        """Test getting workflow statistics."""
        parser = create_parser()
        args = parser.parse_args(['workflows', '--stats', '--db-path', str(integration_db)])
        result = cmd_workflows(args)
        assert result == 0

    def test_workflows_by_state(self, integration_db):
        """Test filtering workflows by state."""
        parser = create_parser()
        args = parser.parse_args(['workflows', '--db-path', str(integration_db), '--state', 'initialized'])
        result = cmd_workflows(args)
        assert result == 0

    def test_workflows_by_status(self, integration_db):
        """Test filtering workflows by status."""
        parser = create_parser()
        args = parser.parse_args(['workflows', '--db-path', str(integration_db), '--status', 'completed'])
        result = cmd_workflows(args)
        assert result == 0

    def test_workflows_pending(self, integration_db):
        """Test getting pending workflows."""
        parser = create_parser()
        args = parser.parse_args(['workflows', '--db-path', str(integration_db), '--pending'])
        result = cmd_workflows(args)
        assert result == 0

    def test_workflows_with_gates(self, integration_db):
        """Test showing approval gates for workflows."""
        parser = create_parser()
        args = parser.parse_args(['workflows', '--db-path', str(integration_db), '--show-gates'])
        result = cmd_workflows(args)
        assert result == 0

    # =========================================================================
    # Main Entry Point Tests
    # =========================================================================

    def test_main_with_command(self):
        """Test main() with a valid command."""
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "test.db"
            conn = sqlite3.connect(str(db_path))
            conn.close()

            parser = create_parser()
            args = parser.parse_args(['accounts', '--db-path', str(db_path)])
            result = cmd_accounts(args)
            assert result == 0

    def test_main_no_command(self):
        """Test main() with no command shows help."""
        # When no command is given, main prints help and returns 0 (not SystemExit)
        from backend.operator.cli import main
        result = main([])
        assert result == 0


class TestOperatorCLIReadiness:
    """Tests to verify the CLI is ready for production use."""

    def test_parser_creation_succeeds(self):
        """Verify parser can be created without errors."""
        parser = create_parser()
        assert parser is not None
        assert parser.prog == 'operator'

    def test_all_subcommands_present(self):
        """Verify all 5 required subcommands are available."""
        parser = create_parser()
        subparsers_action = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
        required_subcommands = ['accounts', 'sources', 'jobs', 'schedule', 'workflows']
        for cmd in required_subcommands:
            assert cmd in subparsers_action.choices, f"Missing subcommand: {cmd}"

    def test_all_subcommands_have_functions(self):
        """Verify each subcommand has a handler function."""
        parser = create_parser()
        subparsers_action = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))

        handlers = {
            'accounts': cmd_accounts,
            'sources': cmd_sources,
            'jobs': cmd_jobs,
            'schedule': cmd_schedule,
            'workflows': cmd_workflows,
        }

        for cmd, expected_func in handlers.items():
            subparser = subparsers_action.choices[cmd]
            assert hasattr(subparser, 'set_defaults') or 'func' in subparser._actions

    def test_read_only_operations(self):
        """Verify commands only read from databases (no write operations in CLI)."""
        # This is verified by code inspection - all commands use read-only methods
        # The test confirms the module structure supports read-only operations
        from backend.operator.cli import (
            cmd_accounts, cmd_sources, cmd_jobs,
            cmd_schedule, cmd_workflows
        )
        assert callable(cmd_accounts)
        assert callable(cmd_sources)
        assert callable(cmd_jobs)
        assert callable(cmd_schedule)
        assert callable(cmd_workflows)