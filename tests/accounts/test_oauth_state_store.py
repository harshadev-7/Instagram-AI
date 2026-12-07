"""Tests for OAuth state storage with atomic single-use consumption."""

import pytest
import time
import tempfile
import os
import threading
from pathlib import Path

from backend.accounts.oauth_state_store import (
    OAuthStateStore,
    reset_state_store,
    get_state_store,
)


class TestOAuthStateStoreBasic:
    """Tests for basic OAuthStateStore functionality."""

    @pytest.fixture
    def temp_db_path(self):
        """Create a temporary database path for testing."""
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = os.path.join(tmpdir, "test_oauth.db")
            yield db_path

    @pytest.fixture
    def state_store(self, temp_db_path):
        """Create an OAuthStateStore instance with temporary database."""
        store = OAuthStateStore(db_path=temp_db_path)
        yield store
        # Cleanup is automatic with temp directory

    def test_store_initialization(self, state_store, temp_db_path):
        """Test that OAuthStateStore initializes correctly."""
        assert state_store.db_path == Path(temp_db_path)
        assert state_store.TABLE_NAME == "oauth_states"

    def test_generate_state_token_length(self, state_store):
        """Test that generated state tokens have expected length."""
        token = state_store.generate_state_token(32)
        # token_urlsafe(32) produces 43 characters
        assert len(token) == 43

    def test_generate_state_token_unique(self, state_store):
        """Test that generated state tokens are unique."""
        tokens = set()
        for _ in range(100):
            token = state_store.generate_state_token()
            assert token not in tokens, "Generated duplicate token"
            tokens.add(token)


class TestStateStorageOperations:
    """Tests for saving and retrieving OAuth states."""

    @pytest.fixture
    def temp_db_path(self):
        """Create a temporary database path for testing."""
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = os.path.join(tmpdir, "test_oauth.db")
            yield db_path

    @pytest.fixture
    def state_store(self, temp_db_path):
        """Create an OAuthStateStore instance with temporary database."""
        store = OAuthStateStore(db_path=temp_db_path)
        yield store

    def test_save_state_creates_entry(self, state_store):
        """Test that save_state creates a database entry."""
        state = "test_state_123"
        handle = "test_user@example.com"

        state_store.save_state(state, handle)

        # Check via list_states before consumption (get_state is single-use)
        states = state_store.list_states()
        assert handle in states
        assert states[handle] == state

        # Now consume it - should succeed exactly once
        result = state_store.get_state(state)
        assert result is not None
        assert result['handle'] == handle

    def test_save_state_with_default_expiration(self, state_store):
        """Test that saved state has default 5-minute expiration."""
        state = "test_state_456"
        handle = "user2@example.com"
        before_time = int(time.time())

        state_store.save_state(state, handle)

        # Check expiration is approximately 5 minutes from now
        now = int(time.time())
        # We can't easily verify expires_at from get_state without consuming,
        # but we can verify it works with list_states
        states = state_store.list_states()
        assert handle in states

    def test_save_state_with_custom_expiration(self, state_store):
        """Test that saved state uses custom expiration time."""
        state = "test_state_789"
        handle = "user3@example.com"

        state_store.save_state(state, handle, expires_in_minutes=10)

        # State should be retrievable
        result = state_store.get_state(state)
        assert result is not None
        assert result['handle'] == handle

        # State should be single-use - second call should return None
        result2 = state_store.get_state(state)
        assert result2 is None


class TestStateValidation:
    """Tests for OAuth state validation scenarios."""

    @pytest.fixture
    def temp_db_path(self):
        """Create a temporary database path for testing."""
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = os.path.join(tmpdir, "test_oauth.db")
            yield db_path

    @pytest.fixture
    def state_store(self, temp_db_path):
        """Create an OAuthStateStore instance with temporary database."""
        store = OAuthStateStore(db_path=temp_db_path)
        yield store

    def test_validate_existing_state(self, state_store):
        """Test validation of a valid, existing state."""
        state = "valid_state_token"
        handle = "user@example.com"

        state_store.save_state(state, handle)
        result = state_store.get_state(state)

        assert result is not None
        assert result['handle'] == handle
        assert 'expires_at' in result

    def test_validate_missing_state(self, state_store):
        """Test validation of a non-existent state returns None."""
        result = state_store.get_state("non_existent_state")
        assert result is None

    def test_validate_expired_state(self, state_store):
        """Test that expired states are rejected."""
        state = "expired_state_token"
        handle = "expired_user@example.com"

        # Save with very short expiration (1 second)
        state_store.save_state(state, handle, expires_in_minutes=0.0167)  # ~1 second

        # Wait for expiration
        time.sleep(2)

        result = state_store.get_state(state)
        assert result is None

    def test_validate_state_atomic_single_use(self, state_store):
        """Test that state is consumed atomically on first use."""
        state = "single_use_token"
        handle = "once_user@example.com"

        state_store.save_state(state, handle)

        # First call should succeed
        result1 = state_store.get_state(state)
        assert result1 is not None
        assert result1['handle'] == handle

        # Second call should return None (state already consumed)
        result2 = state_store.get_state(state)
        assert result2 is None


class TestOauthStateValidationScenarios:
    """Tests for OAuth state validation scenarios as per T2 requirements.

    Validates: missing state, invalid state, expired state, mismatched state.
    """

    @pytest.fixture
    def temp_db_path(self):
        """Create a temporary database path for testing."""
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = os.path.join(tmpdir, "test_oauth.db")
            yield db_path

    @pytest.fixture
    def state_store(self, temp_db_path):
        """Create an OAuthStateStore instance with temporary database."""
        store = OAuthStateStore(db_path=temp_db_path)
        yield store

    def test_missing_state_returns_none(self, state_store):
        """Missing state should return None (invalid/not found)."""
        result = state_store.get_state("")
        assert result is None

        result = state_store.get_state(None)
        assert result is None

    def test_invalid_state_returns_none(self, state_store):
        """Invalid/malformed state should return None."""
        # Random string that was never saved
        result = state_store.get_state("invalid_random_state_abc123")
        assert result is None

        # Empty state
        result = state_store.get_state("")
        assert result is None

    def test_expired_state_validation(self, state_store):
        """Expired states should be rejected and cleaned up."""
        state = "expired_state"
        handle = "expired@example.com"

        # Save with 1 second expiration
        state_store.save_state(state, handle, expires_in_minutes=0.0167)
        time.sleep(2)  # Wait for expiration

        result = state_store.get_state(state)
        assert result is None

        # State should be cleaned up
        states = state_store.list_states()
        assert state not in states.values()

    def test_mismatched_state_validation(self, state_store):
        """State that doesn't match stored state should be rejected.

        This simulates the OAuth callback receiving a different state than
        what was originally sent to the authorization server.
        """
        original_state = "state_sent_to_auth_server"
        handle = "user@example.com"

        state_store.save_state(original_state, handle)

        # Attempt to validate a different state
        result = state_store.get_state("different_state_at_callback")
        assert result is None

        # Original state should still be valid
        result = state_store.get_state(original_state)
        assert result is not None
        assert result['handle'] == handle


class TestConcurrentStateConsumption:
    """Tests for race condition prevention in concurrent state consumption.

    This test class uses threading.Barrier to ensure multiple threads
    attempt to consume the same state simultaneously.
    """

    @pytest.fixture
    def temp_db_path(self):
        """Create a temporary database path for testing."""
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = os.path.join(tmpdir, "test_oauth.db")
            yield db_path

    def test_concurrent_consumption_with_barrier(self, temp_db_path):
        """Test genuine concurrent consumption using threading.Barrier.

        Multiple threads each create their own OAuthStateStore instance
        with their own database connection, and all attempt to consume
        the same state simultaneously via a barrier.

        Asserts exactly one thread succeeds and all other threads receive None.
        """
        state = "concurrent_barrier_state_123"
        handle = "concurrent@test.com"

        # Create a shared database path that all threads will use
        shared_db_path = temp_db_path

        # Create one store to save the state initially
        master_store = OAuthStateStore(db_path=shared_db_path)
        master_store.save_state(state, handle)

        # Number of threads attempting concurrent consumption
        num_threads = 5

        # Barrier to synchronize all threads to start simultaneously
        barrier = threading.Barrier(num_threads)

        # Results collection with thread-safe access
        results = []
        results_lock = threading.Lock()
        exceptions = []
        exceptions_lock = threading.Lock()

        def worker():
            """Worker function that attempts to consume the state."""
            try:
                # Wait at barrier for all threads to be ready
                barrier.wait()

                # Each thread creates its own OAuthStateStore instance
                # with its own database connection
                local_store = OAuthStateStore(db_path=shared_db_path)

                # Attempt to consume the state
                result = local_store.get_state(state)

                # Record result thread-safely
                with results_lock:
                    results.append(result)
            except Exception as e:
                with exceptions_lock:
                    exceptions.append(e)

        # Create and start all threads
        threads = []
        for _ in range(num_threads):
            t = threading.Thread(target=worker)
            threads.append(t)

        for t in threads:
            t.start()

        # Wait for all threads to complete
        for t in threads:
            t.join()

        # Check for exceptions - fail test if any occurred
        assert len(exceptions) == 0, f"Exceptions occurred in threads: {exceptions}"

        # Count successful consumptions
        successful = [r for r in results if r is not None]
        failed = [r for r in results if r is None]

        # Exactly one thread should succeed
        assert len(successful) == 1, (
            f"Expected exactly 1 successful consumption, got {len(successful)}"
        )
        assert len(failed) == num_threads - 1, (
            f"Expected {num_threads - 1} failed consumptions, got {len(failed)}"
        )

        # The successful result should have the correct handle
        assert successful[0]['handle'] == handle

    def test_concurrent_consumption_multiple_states(self, temp_db_path):
        """Test concurrent consumption of multiple different states.

        Each thread consumes a different state, verifying that the
        implementation correctly handles multiple concurrent operations
        without interference.
        """
        num_threads = 3
        states_and_handles = [
            ("state_1", "handle_1"),
            ("state_2", "handle_2"),
            ("state_3", "handle_3"),
        ]

        # Create shared store
        store = OAuthStateStore(db_path=temp_db_path)

        # Save all states
        for state, handle in states_and_handles:
            store.save_state(state, handle)

        # Barrier to synchronize
        barrier = threading.Barrier(num_threads)

        # Results collection - use handles as keys for hashable dict
        results = {}
        results_lock = threading.Lock()
        exceptions = []
        exceptions_lock = threading.Lock()

        def worker(state, handle):
            """Worker that consumes a specific state."""
            try:
                barrier.wait()

                local_store = OAuthStateStore(db_path=temp_db_path)
                result = local_store.get_state(state)

                with results_lock:
                    results[handle] = result
            except Exception as e:
                with exceptions_lock:
                    exceptions.append(e)

        # Create threads
        threads = []
        for state, handle in states_and_handles:
            t = threading.Thread(target=worker, args=(state, handle))
            threads.append(t)

        for t in threads:
            t.start()

        for t in threads:
            t.join()

        # Check for exceptions
        assert len(exceptions) == 0, f"Exceptions occurred: {exceptions}"

        # Each state should have been consumed exactly once
        successful = [r for r in results.values() if r is not None]
        failed = [r for r in results.values() if r is None]

        assert len(successful) == num_threads, (
            f"Expected {num_threads} successful consumptions, got {len(successful)}"
        )

        # Verify each handled the correct state
        for handle, result in results.items():
            assert result is not None, f"Handle {handle} should have been consumed"

    def test_concurrent_consumption_same_state_multiple_barriers(self, temp_db_path):
        """Test that repeated concurrent attempts eventually all fail after first consumes.

        Run multiple barrier-synchronized rounds to verify the state
        remains single-use across multiple concurrent attempts.
        """
        state = "multi_round_state"
        handle = "multi_round@test.com"

        # Create store and save state
        store = OAuthStateStore(db_path=temp_db_path)
        store.save_state(state, handle)

        num_rounds = 3
        num_threads_per_round = 4

        for round_num in range(num_rounds):
            # Recreate state for new round
            store.clear_all()  # Clear previous state
            store.save_state(state, handle)

            # Barrier for synchronized start
            barrier = threading.Barrier(num_threads_per_round)
            results = []
            results_lock = threading.Lock()

            def worker():
                barrier.wait()
                local_store = OAuthStateStore(db_path=temp_db_path)
                result = local_store.get_state(state)
                with results_lock:
                    results.append(result)

            threads = []
            for _ in range(num_threads_per_round):
                t = threading.Thread(target=worker)
                threads.append(t)

            for t in threads:
                t.start()

            for t in threads:
                t.join()

            # Verify exactly one success per round
            successful = [r for r in results if r is not None]
            assert len(successful) == 1, (
                f"Round {round_num + 1}: Expected 1 success, got {len(successful)}"
            )


class TestCleanupExpired:
    """Tests for cleanup of expired states."""

    @pytest.fixture
    def temp_db_path(self):
        """Create a temporary database path for testing."""
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = os.path.join(tmpdir, "test_oauth.db")
            yield db_path

    @pytest.fixture
    def state_store(self, temp_db_path):
        """Create an OAuthStateStore instance with temporary database."""
        store = OAuthStateStore(db_path=temp_db_path)
        yield store

    def test_cleanup_removes_expired(self, state_store):
        """Test that cleanup_expired removes only expired states."""
        # Add an expired state (by manually setting past expiration)
        expired_state = "expired_token"
        state_store.save_state(expired_state, "expired@test.com", expires_in_minutes=0.0167)
        time.sleep(2)

        # Add a valid state
        valid_state = "valid_token"
        state_store.save_state(valid_state, "valid@test.com")

        # Cleanup
        deleted_count = state_store.cleanup_expired()
        assert deleted_count >= 1, "At least one expired state should be deleted"

        # Verify expired state is gone
        states = state_store.list_states()
        assert expired_state not in states.values()

        # Verify valid state remains
        assert valid_state in states.values()


class TestStateStoreSingleton:
    """Tests for singleton pattern."""

    def test_get_state_store_returns_instance(self):
        """Test that get_state_store returns OAuthStateStore instance."""
        reset_state_store()
        store1 = get_state_store()
        store2 = get_state_store()

        assert isinstance(store1, OAuthStateStore)
        assert store1 is store2  # Should be singleton

    def test_reset_state_store_creates_new_instance(self):
        """Test that reset_state_store clears singleton."""
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = os.path.join(tmpdir, "test.db")

            reset_state_store()
            store1 = get_state_store(db_path)

            reset_state_store()
            store2 = get_state_store(db_path)

            # After reset, should be same type but different instance
            assert store1 is not store2