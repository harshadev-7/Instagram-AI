#!/usr/bin/env python3
"""Run OAuth flow for first Instagram Creator account connection.

This script:
1. Starts the callback server on localhost:8081
2. Initiates OAuth for an Instagram Creator account
3. Displays the authorization URL for the user to open
4. Waits for callback and completes the connection

Usage:
    python run_connect_account.py <instagram_handle>

Example:
    python run_connect_account.py my_creator_account

Do not print credentials or tokens. Do not publish anything.
"""

import os
import sys
import threading
import time
from pathlib import Path

# Ensure project root is importable
sys.path.insert(0, str(Path(__file__).parent))

from backend.accounts import AccountService, OAuthConfig, config as config_module
from backend.accounts.callback_server import CallbackServer
from backend.accounts.oauth_state_store import get_state_store, reset_state_store


def verify_oauth_config():
    """Verify OAuth environment variables are set."""
    client_id = os.environ.get('META_CLIENT_ID')
    client_secret = os.environ.get('META_CLIENT_SECRET')
    redirect_uri = os.environ.get('META_REDIRECT_URI', 'http://localhost:8081/oauth/callback')

    if not client_id:
        print("ERROR: META_CLIENT_ID is not set")
        return None
    if not client_secret:
        print("ERROR: META_CLIENT_SECRET is not set")
        return None

    return OAuthConfig(
        client_id=client_id,
        client_secret=client_secret,
        redirect_uri=redirect_uri,
    )


def main():
    if len(sys.argv) < 2:
        print("Usage: python run_connect_account.py <instagram_handle>")
        print("Example: python run_connect_account.py my_creator_account")
        sys.exit(1)

    handle = sys.argv[1].lstrip('@').lower()
    print(f"Connecting Instagram account: @{handle}")
    print("=" * 60)

    # Verify OAuth config
    oauth_config = verify_oauth_config()
    if not oauth_config:
        sys.exit(1)

    # Reset state store for clean session
    reset_state_store()

    # Create account service
    db_path = "data/accounts.db"
    service = AccountService(db_path=db_path, oauth_config=oauth_config)

    # Check if account already exists
    existing = service.db.get_by_handle(handle)
    if existing:
        print(f"Account @{handle} already exists with status: {existing.account_status.value}")
        if existing.account_status.value == 'connected':
            print("Account is already connected.")
            sys.exit(0)

    # Step 1: Initiate OAuth connection
    print("\nStep 1: Initializing OAuth connection...")
    try:
        auth_url = service.initiate_connection(handle=handle)
    except RuntimeError as e:
        print(f"ERROR: {e}")
        sys.exit(1)

    print(f"\nStep 2: Authorization URL generated")
    print("-" * 40)
    print("Please open this URL in your browser to authorize Instagram:")
    print("-" * 40)
    print(auth_url)
    print("-" * 40)

    # Step 3: Start callback server
    print("\nStep 3: Starting callback server on localhost:8081...")
    server = CallbackServer(host="localhost", port=8081)

    try:
        with server:
            print("Callback server started and listening...")
            print("\nWaiting for OAuth callback...")
            print("(Close this terminal or press Ctrl+C to cancel)")
            print()

            # Wait for callback with timeout
            result = server.wait_for_callback(timeout=120)  # 2 minute timeout

            if result.success:
                print("\n" + "=" * 60)
                print("SUCCESS: Account connected!")
                print("=" * 60)
                print(f"Username: {result.username}")
                print(f"Instagram User ID: {result.user_id}")
                print(f"Token expires in: {result.expires_in} seconds")
                print("\nYou can now close this window.")
            else:
                print("\nERROR: Connection failed")
                print(f"Error: {result.error_message}")
                print("\nPlease check:")
                print("  1. The authorization URL was correct")
                print("  2. You authorized the app in Instagram")
                print("  3. The redirect URI in Meta settings matches the configured META_REDIRECT_URI")
                if oauth_config:
                    print(f"     Expected: {oauth_config.redirect_uri}")
                sys.exit(1)

    except KeyboardInterrupt:
        print("\n\nOperation cancelled by user.")
        sys.exit(130)
    finally:
        reset_state_store()


if __name__ == "__main__":
    main()