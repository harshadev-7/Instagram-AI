"""Database layer for compliance check tracking.

This module provides SQLite persistence for compliance rules and checks
with proper schema migrations and efficient querying for compliance tracking.
"""

import sqlite3
import json
from datetime import datetime
from pathlib import Path
from typing import Optional, List, Iterator, Dict
from contextlib import contextmanager

from .models import (
    ComplianceCheck,
    ComplianceCheckResult,
    ComplianceRule,
    ComplianceRuleSeverity,
    ComplianceRuleType,
    ComplianceStatus,
)


class ComplianceDatabase:
    """Database for storing compliance rules and check results.

    Provides persistence for compliance rules and checks with proper schema
    migrations and efficient querying for compliance tracking.
    """

    def __init__(self, db_path: str = "data/compliance.db"):
        """Initialize the compliance database.

        Args:
            db_path: Path to SQLite database file.
        """
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _init_db(self) -> None:
        """Initialize the database schema with migrations."""
        with self._get_connection() as conn:
            # Create migrations table if not exists
            conn.execute('''
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version INTEGER PRIMARY KEY,
                    applied_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    description TEXT
                )
            ''')

            # Check current migration version
            current_version = self._get_current_version(conn)

            # Apply migrations
            if current_version < 1:
                self._apply_migration_v1(conn)
            if current_version < 2:
                self._apply_migration_v2(conn)
            if current_version < 3:
                self._apply_migration_v3(conn)

            conn.commit()

    def _get_current_version(self, conn: sqlite3.Connection) -> int:
        """Get current migration version.

        Args:
            conn: Database connection.

        Returns:
            Current migration version.
        """
        result = conn.execute(
            "SELECT MAX(version) FROM schema_migrations"
        ).fetchone()
        return result[0] if result and result[0] is not None else 0

    def _apply_migration_v1(self, conn: sqlite3.Connection) -> None:
        """Apply migration v1 - initial compliance tables.

        Creates:
        - compliance_rules: Table of compliance policy rules
        - compliance_checks: Table of compliance check results per source
        """
        conn.execute('''
            CREATE TABLE IF NOT EXISTS compliance_rules (
                id TEXT PRIMARY KEY DEFAULT (lower(hex(randomblob(16)))),
                rule_type TEXT NOT NULL,
                severity TEXT NOT NULL DEFAULT 'warning',
                name TEXT NOT NULL,
                description TEXT NOT NULL,
                version TEXT DEFAULT '1.0',
                check_parameters TEXT DEFAULT '{}',
                platforms TEXT DEFAULT '["*"]',
                enabled INTEGER NOT NULL DEFAULT 1,
                requires_override INTEGER NOT NULL DEFAULT 0,
                audit_only INTEGER NOT NULL DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                created_by TEXT
            )
        ''')

        conn.execute('''
            CREATE INDEX IF NOT EXISTS idx_rules_type
            ON compliance_rules(rule_type)
        ''')

        conn.execute('''
            CREATE INDEX IF NOT EXISTS idx_rules_severity
            ON compliance_rules(severity)
        ''')

        conn.execute('''
            CREATE INDEX IF NOT EXISTS idx_rules_enabled
            ON compliance_rules(enabled)
        ''')

        conn.execute('''
            CREATE INDEX IF NOT EXISTS idx_rules_created
            ON compliance_rules(created_at)
        ''')

        conn.execute('''
            CREATE TABLE IF NOT EXISTS compliance_checks (
                id TEXT PRIMARY KEY DEFAULT (lower(hex(randomblob(16)))),
                source_uuid TEXT NOT NULL,
                platform TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                overall_result TEXT DEFAULT '',
                is_blocked INTEGER NOT NULL DEFAULT 0,
                blocking_reason TEXT DEFAULT '',
                override_approved INTEGER NOT NULL DEFAULT 0,
                override_approved_by TEXT DEFAULT '',
                override_approved_at TIMESTAMP DEFAULT NULL,
                override_notes TEXT DEFAULT '',
                checked_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                checked_by TEXT DEFAULT '',
                checks_json TEXT DEFAULT '[]',
                violations_json TEXT DEFAULT '[]',
                warnings_json TEXT DEFAULT '[]',
                recommendations_json TEXT DEFAULT '[]'
            )
        ''')

        conn.execute('''
            CREATE INDEX IF NOT EXISTS idx_checks_source
            ON compliance_checks(source_uuid)
        ''')

        conn.execute('''
            CREATE INDEX IF NOT EXISTS idx_checks_status
            ON compliance_checks(status)
        ''')

        conn.execute('''
            CREATE INDEX IF NOT EXISTS idx_checks_platform
            ON compliance_checks(platform)
        ''')

        conn.execute('''
            CREATE INDEX IF NOT EXISTS idx_checks_blocked
            ON compliance_checks(is_blocked)
        ''')

        conn.commit()

    def _apply_migration_v3(self, conn: sqlite3.Connection) -> None:
        """Apply migration v3 - add policy_config column.

        Adds the policy_config column to compliance_checks table for
        storing policy configuration that controls default behavior for
        compliance statuses like IDENTITY_UNKNOWN and WARN.
        """
        conn.execute('''
            ALTER TABLE compliance_checks
            ADD COLUMN policy_config TEXT DEFAULT '{}'
        ''')

        conn.execute('''
            INSERT INTO schema_migrations (version, description)
            VALUES (3, 'Add policy_config column to compliance_checks for configurable policy behavior')
        ''')

        conn.commit()

    def _apply_migration_v2(self, conn: sqlite3.Connection) -> None:
        """Apply migration v2 - add approval_reason column.

        Adds the approval_reason column to compliance_checks table for
        storing business justification for override approvals.
        """
        conn.execute('''
            ALTER TABLE compliance_checks
            ADD COLUMN approval_reason TEXT DEFAULT NULL
        ''')

        conn.execute('''
            INSERT INTO schema_migrations (version, description)
            VALUES (2, 'Add approval_reason column to compliance_checks for override justification tracking')
        ''')

        conn.commit()

    @contextmanager
    def _get_connection(self) -> Iterator[sqlite3.Connection]:
        """Get a database connection.

        Yields:
            SQLite connection object.
        """
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        try:
            yield conn
        finally:
            conn.close()

    def _row_to_check(self, row: sqlite3.Row) -> ComplianceCheck:
        """Convert database row to ComplianceCheck model.

        Args:
            row: Database row.

        Returns:
            ComplianceCheck instance.
        """
        data = dict(row)

        # Parse JSON fields
        if data.get('checks_json'):
            data['checks'] = json.loads(data['checks_json'])
        else:
            data['checks'] = []

        if data.get('violations_json'):
            data['violations'] = json.loads(data['violations_json'])
        else:
            data['violations'] = []

        if data.get('warnings_json'):
            data['warnings'] = json.loads(data['warnings_json'])
        else:
            data['warnings'] = []

        if data.get('recommendations_json'):
            data['recommendations'] = json.loads(data['recommendations_json'])
        else:
            data['recommendations'] = []

        # Parse datetime fields
        for field in ['override_approved_at', 'checked_at']:
            if data.get(field):
                try:
                    data[field] = datetime.fromisoformat(str(data[field]))
                except (ValueError, TypeError):
                    data[field] = None
            else:
                data[field] = None

        # Convert status enum
        if data.get('status'):
            data['status'] = ComplianceStatus(data['status'])

        # Convert boolean-like fields from integers
        data['is_blocked'] = bool(data.get('is_blocked', 0))
        data['override_approved'] = bool(data.get('override_approved', 0))

        # Parse policy_config JSON field
        if data.get('policy_config'):
            try:
                data['policy_config'] = json.loads(data['policy_config'])
            except (ValueError, TypeError):
                data['policy_config'] = {}
        else:
            data['policy_config'] = {}

        return ComplianceCheck(**data)

    def _model_to_row(self, check: ComplianceCheck) -> dict:
        """Convert ComplianceCheck model to database row dict.

        Args:
            check: ComplianceCheck instance.

        Returns:
            Dictionary with row data.
        """
        checks_json = json.dumps(check.checks) if check.checks else '[]'
        violations_json = json.dumps(check.violations) if check.violations else '[]'
        warnings_json = json.dumps(check.warnings) if check.warnings else '[]'
        recommendations_json = json.dumps(check.recommendations) if check.recommendations else '[]'
        policy_config_json = json.dumps(check.policy_config) if check.policy_config else '{}'

        return {
            'id': check.id,
            'source_uuid': check.source_uuid,
            'platform': check.platform,
            'status': check.status.value if check.status else 'pending',
            'overall_result': check.overall_result,
            'is_blocked': 1 if check.is_blocked else 0,
            'blocking_reason': check.blocking_reason or '',
            'override_approved': 1 if check.override_approved else 0,
            'override_approved_by': check.override_approved_by or '',
            'override_approved_at': check.override_approved_at.isoformat() if check.override_approved_at else None,
            'override_notes': check.override_notes or '',
            'approval_reason': check.approval_reason or '',
            'checked_at': check.checked_at.isoformat() if check.checked_at else None,
            'checked_by': check.checked_by or '',
            'checks_json': checks_json,
            'violations_json': violations_json,
            'warnings_json': warnings_json,
            'recommendations_json': recommendations_json,
            'policy_config': policy_config_json,
        }

    def add_rule(self, rule: ComplianceRule) -> ComplianceRule:
        """Add a new compliance rule to the database.

        Args:
            rule: ComplianceRule instance.

        Returns:
            The added rule with id set.
        """
        row = {
            'id': rule.id,
            'rule_type': rule.rule_type.value,
            'severity': rule.severity.value,
            'name': rule.name,
            'description': rule.description,
            'version': rule.version,
            'check_parameters': json.dumps(rule.check_parameters) if rule.check_parameters else '{}',
            'platforms': json.dumps(rule.platforms) if rule.platforms else '["*"]',
            'enabled': 1 if rule.enabled else 0,
            'requires_override': 1 if rule.requires_override else 0,
            'audit_only': 1 if rule.audit_only else 0,
            'created_by': rule.created_by,
        }

        with self._get_connection() as conn:
            conn.execute('''
                INSERT INTO compliance_rules (
                    id, rule_type, severity, name, description,
                    version, check_parameters, platforms,
                    enabled, requires_override, audit_only, created_by
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''', tuple(row.values()))
            conn.commit()

            # Verify the rule was added
            added = conn.execute(
                'SELECT id FROM compliance_rules WHERE id = ?', (rule.id,)
            ).fetchone()
            if added is None:
                raise RuntimeError("Failed to add compliance rule to database")

        return rule

    def get_rule(self, rule_id: str) -> Optional[ComplianceRule]:
        """Get a compliance rule by ID.

        Args:
            rule_id: Rule ID.

        Returns:
            ComplianceRule or None.
        """
        with self._get_connection() as conn:
            row = conn.execute(
                'SELECT * FROM compliance_rules WHERE id = ?', (rule_id,)
            ).fetchone()
            if row:
                return self._row_to_rule(row)
        return None

    def get_rules_by_type(self, rule_type: ComplianceRuleType) -> List[ComplianceRule]:
        """Get all rules of a specific type.

        Args:
            rule_type: ComplianceRuleType to filter by.

        Returns:
            List of ComplianceRule instances.
        """
        with self._get_connection() as conn:
            rows = conn.execute(
                'SELECT * FROM compliance_rules WHERE rule_type = ?',
                (rule_type.value,)
            ).fetchall()
            return [self._row_to_rule(row) for row in rows]

    def get_rules_by_severity(self, severity: ComplianceRuleSeverity) -> List[ComplianceRule]:
        """Get all rules of a specific severity.

        Args:
            severity: ComplianceRuleSeverity to filter by.

        Returns:
            List of ComplianceRule instances.
        """
        with self._get_connection() as conn:
            rows = conn.execute(
                'SELECT * FROM compliance_rules WHERE severity = ?',
                (severity.value,)
            ).fetchall()
            return [self._row_to_rule(row) for row in rows]

    def get_enabled_rules(self) -> List[ComplianceRule]:
        """Get all enabled compliance rules.

        Returns:
            List of enabled ComplianceRule instances.
        """
        with self._get_connection() as conn:
            rows = conn.execute(
                'SELECT * FROM compliance_rules WHERE enabled = 1'
            ).fetchall()
            return [self._row_to_rule(row) for row in rows]

    def get_all_rules(self) -> List[ComplianceRule]:
        """Get all compliance rules.

        Returns:
            List of all ComplianceRule instances.
        """
        with self._get_connection() as conn:
            rows = conn.execute('SELECT * FROM compliance_rules').fetchall()
            return [self._row_to_rule(row) for row in rows]

    def update_rule(self, rule: ComplianceRule) -> ComplianceRule:
        """Update an existing compliance rule.

        Args:
            rule: ComplianceRule instance with id set.

        Returns:
            The updated rule.
        """
        if rule.id is None:
            raise ValueError("Cannot update rule without id")

        row = {
            'id': rule.id,
            'rule_type': rule.rule_type.value,
            'severity': rule.severity.value,
            'name': rule.name,
            'description': rule.description,
            'version': rule.version,
            'check_parameters': json.dumps(rule.check_parameters) if rule.check_parameters else '{}',
            'platforms': json.dumps(rule.platforms) if rule.platforms else '["*"]',
            'enabled': 1 if rule.enabled else 0,
            'requires_override': 1 if rule.requires_override else 0,
            'audit_only': 1 if rule.audit_only else 0,
            'updated_at': datetime.now().isoformat(),
        }

        with self._get_connection() as conn:
            conn.execute('''
                UPDATE compliance_rules SET
                    rule_type = :rule_type,
                    severity = :severity,
                    name = :name,
                    description = :description,
                    version = :version,
                    check_parameters = :check_parameters,
                    platforms = :platforms,
                    enabled = :enabled,
                    requires_override = :requires_override,
                    audit_only = :audit_only,
                    updated_at = :updated_at
                WHERE id = :id
            ''', {**row, 'id': rule.id})
            conn.commit()

        return rule

    def delete_rule(self, rule_id: str) -> bool:
        """Delete a compliance rule by ID.

        Args:
            rule_id: Rule ID.

        Returns:
            True if deleted, False if not found.
        """
        with self._get_connection() as conn:
            cursor = conn.execute(
                'DELETE FROM compliance_rules WHERE id = ?', (rule_id,)
            )
            conn.commit()
            return cursor.rowcount > 0

    def add_check(self, check: ComplianceCheck) -> ComplianceCheck:
        """Add a new compliance check result to the database.

        Args:
            check: ComplianceCheck instance.

        Returns:
            The added check with id set.
        """
        row = self._model_to_row(check)

        with self._get_connection() as conn:
            conn.execute('''
                INSERT INTO compliance_checks (
                    id, source_uuid, platform, status, overall_result,
                    is_blocked, blocking_reason,
                    override_approved, override_approved_by,
                    override_approved_at, override_notes, approval_reason,
                    checked_at, checked_by,
                    checks_json, violations_json, warnings_json, recommendations_json,
                    policy_config
                ) VALUES (
                    :id, :source_uuid, :platform, :status, :overall_result,
                    :is_blocked, :blocking_reason,
                    :override_approved, :override_approved_by,
                    :override_approved_at, :override_notes, :approval_reason,
                    :checked_at, :checked_by,
                    :checks_json, :violations_json, :warnings_json, :recommendations_json,
                    :policy_config
                )
            ''', row)
            conn.commit()

            # Verify the check was added
            added = conn.execute(
                'SELECT id FROM compliance_checks WHERE id = ?', (check.id,)
            ).fetchone()
            if added is None:
                raise RuntimeError("Failed to add compliance check to database")

        return check

    def update_check(self, check: ComplianceCheck) -> ComplianceCheck:
        """Update an existing compliance check.

        Args:
            check: ComplianceCheck instance with id set.

        Returns:
            The updated check.

        Raises:
            ValueError: If check has no id.
        """
        if check.id is None:
            raise ValueError("Cannot update check without id")

        row = self._model_to_row(check)

        with self._get_connection() as conn:
            conn.execute('''
                UPDATE compliance_checks SET
                    source_uuid = :source_uuid,
                    platform = :platform,
                    status = :status,
                    overall_result = :overall_result,
                    is_blocked = :is_blocked,
                    blocking_reason = :blocking_reason,
                    override_approved = :override_approved,
                    override_approved_by = :override_approved_by,
                    override_approved_at = :override_approved_at,
                    override_notes = :override_notes,
                    approval_reason = :approval_reason,
                    checked_at = :checked_at,
                    checked_by = :checked_by,
                    checks_json = :checks_json,
                    violations_json = :violations_json,
                    warnings_json = :warnings_json,
                    recommendations_json = :recommendations_json,
                    policy_config = :policy_config
                WHERE id = :id
            ''', row)
            conn.commit()

        return check

    def get_check_by_id(self, check_id: str) -> Optional[ComplianceCheck]:
        """Get a compliance check by ID.

        Args:
            check_id: Check ID.

        Returns:
            ComplianceCheck or None.
        """
        with self._get_connection() as conn:
            row = conn.execute(
                'SELECT * FROM compliance_checks WHERE id = ?', (check_id,)
            ).fetchone()
            if row:
                return self._row_to_check(row)
        return None

    def get_check_by_source(self, source_uuid: str) -> Optional[ComplianceCheck]:
        """Get the compliance check for a source UUID.

        Args:
            source_uuid: Source video UUID.

        Returns:
            ComplianceCheck or None.
        """
        with self._get_connection() as conn:
            row = conn.execute(
                'SELECT * FROM compliance_checks WHERE source_uuid = ?',
                (source_uuid,)
            ).fetchone()
            if row:
                return self._row_to_check(row)
        return None

    def get_checks_by_platform(self, platform: str) -> List[ComplianceCheck]:
        """Get all compliance checks for a platform.

        Args:
            platform: Platform to filter by.

        Returns:
            List of ComplianceCheck instances.
        """
        with self._get_connection() as conn:
            rows = conn.execute(
                'SELECT * FROM compliance_checks WHERE platform = ?',
                (platform,)
            ).fetchall()
            return [self._row_to_check(row) for row in rows]

    def get_blocked_checks(self) -> List[ComplianceCheck]:
        """Get all blocked compliance checks.

        Returns:
            List of blocked ComplianceCheck instances.
        """
        with self._get_connection() as conn:
            rows = conn.execute(
                'SELECT * FROM compliance_checks WHERE is_blocked = 1'
            ).fetchall()
            return [self._row_to_check(row) for row in rows]

    def get_checks_by_status(self, status: ComplianceStatus) -> List[ComplianceCheck]:
        """Get all compliance checks with a specific status.

        Args:
            status: ComplianceStatus to filter by.

        Returns:
            List of ComplianceCheck instances.
        """
        with self._get_connection() as conn:
            rows = conn.execute(
                'SELECT * FROM compliance_checks WHERE status = ?',
                (status.value,)
            ).fetchall()
            return [self._row_to_check(row) for row in rows]

    def get_all_checks(self) -> List[ComplianceCheck]:
        """Get all compliance checks.

        Returns:
            List of all ComplianceCheck instances.
        """
        with self._get_connection() as conn:
            rows = conn.execute('SELECT * FROM compliance_checks').fetchall()
            return [self._row_to_check(row) for row in rows]

    def delete_check(self, check_id: str) -> bool:
        """Delete a compliance check by ID.

        Args:
            check_id: Check ID.

        Returns:
            True if deleted, False if not found.
        """
        with self._get_connection() as conn:
            cursor = conn.execute(
                'DELETE FROM compliance_checks WHERE id = ?', (check_id,)
            )
            conn.commit()
            return cursor.rowcount > 0

    def clear_all_checks(self) -> int:
        """Delete all compliance checks.

        Returns:
            Number of deleted checks.
        """
        with self._get_connection() as conn:
            cursor = conn.execute('DELETE FROM compliance_checks')
            conn.commit()
            return cursor.rowcount

    def get_rule_stats(self) -> Dict[str, int]:
        """Get statistics about compliance rules.

        Returns:
            Dictionary with count by rule_type and severity.
        """
        with self._get_connection() as conn:
            result = conn.execute('''
                SELECT rule_type, severity, COUNT(*) as count
                FROM compliance_rules
                GROUP BY rule_type, severity
            ''').fetchall()
            stats = {}
            for row in result:
                key = f"{row['rule_type']}:{row['severity']}"
                stats[key] = row['count']
            return stats

    def get_check_stats(self) -> Dict[str, int]:
        """Get statistics about compliance checks.

        Returns:
            Dictionary with count by status.
        """
        with self._get_connection() as conn:
            result = conn.execute('''
                SELECT status, COUNT(*) as count
                FROM compliance_checks
                GROUP BY status
            ''').fetchall()
            return {row['status']: row['count'] for row in result}

    def _row_to_rule(self, row: sqlite3.Row) -> ComplianceRule:
        """Convert database row to ComplianceRule model.

        Args:
            row: Database row.

        Returns:
            ComplianceRule instance.
        """
        data = dict(row)

        # Parse JSON fields
        if data.get('check_parameters'):
            data['check_parameters'] = json.loads(data['check_parameters'])
        else:
            data['check_parameters'] = {}

        if data.get('platforms'):
            data['platforms'] = json.loads(data['platforms'])
        else:
            data['platforms'] = ["*"]

        # Parse datetime fields
        for field in ['created_at', 'updated_at']:
            if data.get(field):
                try:
                    data[field] = datetime.fromisoformat(str(data[field]))
                except (ValueError, TypeError):
                    data[field] = None
            else:
                data[field] = None

        # Convert enum values
        if data.get('rule_type'):
            data['rule_type'] = ComplianceRuleType(data['rule_type'])
        if data.get('severity'):
            data['severity'] = ComplianceRuleSeverity(data['severity'])

        return ComplianceRule(**data)