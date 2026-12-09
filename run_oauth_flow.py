#!/usr/bin/env python3
"""OAuth connection flow for Instagram account.

Usage:
    1. Set environment variables:
       - META_CLIENT_ID: Your Meta App ID
       - META_CLIENT_SECRET: Your Meta App Secret
    2. Run this script: python run_oauth_flow.py <instagram_handle>

The script will:
1. Start the callback server on localhost:8081
2. Generate the authorization URL
3. Print the URL for you to open in your browser
4. Wait for the callback
5. Complete the connection
"""

import os
import sys
import threading
import time
from pathlib import Path

# Add backend to path
sys.path.insert(0, str(Path(__file__).parent))

from backend.accounts import (
    AccountService,
    OAuthConfig,
    CallbackServer,
    reset_state_store,
)


def run_oauth_flow(handle: str):
    """Run the OAuth connection flow.

    Args:
        handle: Instagram handle to connect (with or without @).
    """
    # Load project .env if present, then read credentials from environment
    from backend.common.env import load_project_env

    load_project_env()
    client_id = os.environ.get("META_CLIENT_ID")
    client_secret = os.environ.get("META_CLIENT_SECRET")
    redirect_uri = os.environ.get("META_REDIRECT_URI", "http://localhost:8081/oauth/callback")

    if not client_id or not client_secret:
        print("ERROR: META_CLIENT_ID and META_CLIENT_SECRET environment variables must be set")
        print("\nSet them with:")
        print("  $env:META_CLIENT_ID='your_app_id'")
        print("  $env:META_CLIENT_SECRET='your_app_secret'")
        return False

    print("=" * 60)
    print("Instagram OAuth Connection Flow")
    print("=" * 60)

    # Normalize handle
    handle = handle.lstrip('@').lower()
    print(f"\nConnecting account: @{handle}")

    # Create OAuth config
    oauth_config = OAuthConfig(
        client_id=client_id,
        client_secret=client_secret,
        redirect_uri=redirect_uri,
    )

    # Create account service
    service = AccountService(oauth_config=oauth_config)

    # Reset any previous state
    reset_state_store()

    # Start callback server in background
    print("\nStarting callback server on localhost:8081...")
    server = CallbackServer(port=8081)
    server.start()

    try:
        # Initiate connection
        print("\nGenerating authorization URL...")
        auth_url = service.initiate_connection(handle=handle)

        print("\n" + "=" * 60)
        print("AUTHORIZATION URL")
        print("=" * 60)
        print(f"\n{auth_url}\n")
        print("=" * 60)
        print("\nPlease:")
        print("1. Copy the URL above")
        print("2. Open it in your web browser")
        print("3. Log in to Instagram and authorize the app")
        print("4. Wait for the connection to complete...")
        print("=" * 60 + "\n")

        # Wait for callback (with 2 minute timeout)
        print("Waiting for callback (timeout: 120 seconds)...")
        result = server.wait_for_callback(timeout=120)

        if result.success:
            print("\n" + "=" * 60)
            print("CONNECTION SUCCESSFUL")
            print("=" * 60)
            print(f"\nUsername: {result.username or handle}")
            print(f"Account ID: {result.user_id}")
            print(f"Token expires in: {result.expires_in} seconds")
            print("=" * 60)
        else:
            print("\n" + "=" * 60)
            print("CONNECTION FAILED")
            print("=" * 60)
            print(f"\nError: {result.error_message}")
            print("=" * 60)
            return False

        return True

    except Exception as e:
        print(f"\nException during OAuth flow: {e}")
        return False
    finally:
        server.stop()


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python run_oauth_flow.py <instagram_handle>")
        print("\nExample:")
        print("  $env:META_CLIENT_ID='your_app_id'")
        print("  $env:META_CLIENT_SECRET='your_app_secret'")
        print("  python run_oauth_flow.py myinstagramhandle")
        sys.exit(1)

    handle = sys.argv[1]
    success = run_oauth_flow(handle)
    sys.exit(0 if success else 1)