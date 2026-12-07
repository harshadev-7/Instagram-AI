"""SQLite-based OAuth state storage for Instagram Login.

Provides secure, persistent storage for OAuth state parameters with:
- Cryptographically random state tokens
- 5-minute expiration
- Single-use (deleted after use)
- Thread-safe access

This module is designed for local Windows development using SQLite.
"""

import sqlite3
import secrets
import time
from datetime import datetime, timedelta
from pathlib import Path
from contextlib import contextmanager
from typing import Optional, Dict, Any


class OAuthStateStore:
    """SQLite-based OAuth state storage with expiration and single-use semantics."""

    DEFAULT_EXPIRATION_MINUTES = 5
    TABLE_NAME = "oauth_states"

    def __init__(self, db_path: str = "data/oauth_states.db"):
        """Initialize the OAuth state store.

        Args:
            db_path: Path to SQLite database file for OAuth states.
        """
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _init_db(self) -> None:
        """Initialize the database schema."""
        with self._get_connection() as conn:
            conn.execute(f"""
                CREATE TABLE IF NOT EXISTS {self.TABLE_NAME} (
                    state TEXT PRIMARY KEY,
                    handle TEXT NOT NULL,
                    created_at INTEGER NOT NULL,
                    expires_at INTEGER NOT NULL
                )
            """)
            conn.execute(f"""
                CREATE INDEX IF NOT EXISTS idx_oauth_states_expires
                ON {self.TABLE_NAME}(expires_at)
            """)
            conn.commit()

    @contextmanager
    def _get_connection(self) -> sqlite3.Connection:
        """Get a database connection.

        Yields:
            SQLite connection object.
        """
        conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
        finally:
            conn.close()

    def generate_state_token(self, length: int = 32) -> str:
        """Generate a cryptographically secure state token.

        Args:
            length: Number of random bytes (default 32 = 43 base64 chars).

        Returns:
            URL-safe random string.
        """
        return secrets.token_urlsafe(length)

    def save_state(self, state: str, handle: str, expires_in_minutes: int = None) -> None:
        """Save an OAuth state for later verification.

        Args:
            state: The state parameter to store.
            handle: The Instagram handle associated with this state.
            expires_in_minutes: Expiration time in minutes (default 5).
        """
        if expires_in_minutes is None:
            expires_in_minutes = self.DEFAULT_EXPIRATION_MINUTES

        now = int(time.time())
        expires_at = now + (expires_in_minutes * 60)

        with self._get_connection() as conn:
            conn.execute(
                f"""
                INSERT INTO {self.TABLE_NAME} (state, handle, created_at, expires_at)
                VALUES (?, ?, ?, ?)
                """,
                (state, handle, now, expires_at)
            )
            conn.commit()

    def get_state(self, state: str) -> Optional[Dict[str, Any]]:
        """Get and validate an OAuth state.

        This is SINGLE-USE - the state is atomically deleted after retrieval.
        Uses a single transaction with immediate locking to prevent race conditions
        where the same state could be consumed multiple times concurrently.

        Args:
            state: The state parameter to validate.

        Returns:
            Dict with 'handle' if valid, None if invalid/expired/not found.

        Raises:
            RuntimeError: If database operation fails during state validation.
        """
        now = int(time.time())

        with self._get_connection() as conn:
            # Use IMMEDIATE transaction to lock the database for write operations
            # This prevents race conditions where multiple threads could read the same
            # valid state before either deletes it
            conn.execute("BEGIN IMMEDIATE")

            try:
                # First check if state exists and is not expired
                check_cursor = conn.execute(
                    f"""
                    SELECT state, handle, expires_at
                    FROM {self.TABLE_NAME}
                    WHERE state = ?
                    """,
                    (state,)
                )
                row = check_cursor.fetchone()

                if row is None:
                    conn.execute("ROLLBACK")
                    return None

                # Check expiration
                if row['expires_at'] <= now:
                    # State has expired - delete it and return None
                    conn.execute(
                        f"DELETE FROM {self.TABLE_NAME} WHERE state = ?",
                        (state,)
                    )
                    conn.commit()
                    return None

                # Try to use RETURNING clause (SQLite 3.35.0+)
                try:
                    delete_cursor = conn.execute(
                        f"""
                        DELETE FROM {self.TABLE_NAME}
                        WHERE state = ?
                        RETURNING state, handle, expires_at
                        """,
                        (state,)
                    )

                    consumed_row = delete_cursor.fetchone()

                    if consumed_row is None:
                        # State was already consumed by another concurrent request
                        conn.execute("ROLLBACK")
                        return None

                    conn.commit()
                    return {
                        'handle': consumed_row['handle'],
                        'expires_at': consumed_row['expires_at']
                    }

                except sqlite3.OperationalError as returning_error:
                    # Fallback for older SQLite versions that don't support RETURNING
                    # Use a two-step approach with IMMEDIATE transaction for atomicity
                    if "RETURNING" in str(returning_error):
                        # Re-fetch the row data for the return value
                        # We already have row from our initial SELECT, use that
                        handle = row['handle']
                        expires_at = row['expires_at']

                        # Now delete the state
                        delete_cursor = conn.execute(
                            f"DELETE FROM {self.TABLE_NAME} WHERE state = ?",
                            (state,)
                        )

                        # Check if delete actually affected a row
                        if delete_cursor.rowcount == 0:
                            conn.execute("ROLLBACK")
                            return None

                        conn.commit()
                        return {
                            'handle': handle,
                            'expires_at': expires_at
                        }
                    else:
                        raise

            except sqlite3.OperationalError as e:
                conn.execute("ROLLBACK")
                raise RuntimeError(
                    f"Database operation failed during state validation: {e}"
                ) from e

    def cleanup_expired(self) -> int:
        """Remove all expired states from the database.

        Returns:
            Number of rows deleted.
        """
        now = int(time.time())
        with self._get_connection() as conn:
            cursor = conn.execute(
                f"DELETE FROM {self.TABLE_NAME} WHERE expires_at <= ?",
                (now,)
            )
            conn.commit()
            return cursor.rowcount

    def list_states(self) -> Dict[str, str]:
        """List all non-expired states (for testing/debugging purposes).

        Returns:
            Dict mapping handle to state token.
        """
        now = int(time.time())
        result = {}
        with self._get_connection() as conn:
            cursor = conn.execute(
                f"""
                SELECT state, handle FROM {self.TABLE_NAME}
                WHERE expires_at > ? ORDER BY created_at
                """,
                (now,)
            )
            for row in cursor.fetchall():
                result[row['handle']] = row['state']
        return result

    def clear_all(self) -> int:
        """Clear all states (useful for testing).

        Returns:
            Number of rows deleted.
        """
        with self._get_connection() as conn:
            cursor = conn.execute(f"DELETE FROM {self.TABLE_NAME}")
            conn.commit()
            return cursor.rowcount


# Global singleton for use across the application
_state_store: Optional[OAuthStateStore] = None


def reset_state_store() -> None:
    """Reset the global state store singleton (for testing)."""
    global _state_store
    _state_store = None


def get_state_store(db_path: str = "data/oauth_states.db") -> OAuthStateStore:
    """Get or create the global OAuth state store singleton.

    Args:
        db_path: Path to SQLite database file.

    Returns:
        OAuthStateStore instance.
    """
    global _state_store
    if _state_store is None:
        _state_store = OAuthStateStore(db_path)
    return _state_store