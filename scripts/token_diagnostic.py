"""Secure token diagnostic for Instagram Login.

Prompts for a dashboard-generated access token via getpass, calls
GET https://graph.instagram.com/me?fields=id,username, and prints ONLY:
- HTTP status
- Instagram user ID
- username

The token is never printed, saved, or logged. No database access.
No OAuth flow is initiated.

Run from project root:
    python scripts/token_diagnostic.py
"""

import getpass
import json
import sys
from pathlib import Path

import httpx

# Ensure project root is importable so we can read backend config constants
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from backend.accounts.config import (  # noqa: E402
    META_CLIENT_ID_ENV,
    META_CLIENT_SECRET_ENV,
    META_REDIRECT_URI_ENV,
    DEFAULT_REDIRECT_URI,
)

GRAPH_ME_URL = "https://graph.instagram.com/me"
REQUESTED_FIELDS = "id,username"
TIMEOUT_SECONDS = 30.0


def mask(value: str, visible: int = 4) -> str:
    """Show only the last few characters of a secret for confirmation."""
    if len(value) <= visible:
        return "****"
    return "****" + value[-visible:]


def main() -> int:
    print("=" * 60)
    print("Instagram Token Diagnostic (read-only)")
    print("=" * 60)
    print()

    # ---- Configuration check (no secrets printed) ----
    client_id = None
    client_secret = None
    redirect_uri = None

    try:
        from dotenv import load_dotenv  # optional
        load_dotenv(PROJECT_ROOT / ".env")
    except ImportError:
        pass

    import os
    client_id = os.environ.get(META_CLIENT_ID_ENV)
    client_secret = os.environ.get(META_CLIENT_SECRET_ENV)
    redirect_uri = os.environ.get(META_REDIRECT_URI_ENV, DEFAULT_REDIRECT_URI)

    print("Configuration check (values not shown):")
    print(f"  {META_CLIENT_ID_ENV}:     {'set (' + mask(client_id) + ')' if client_id else 'NOT SET'}")
    print(f"  {META_CLIENT_SECRET_ENV}: {'set (' + mask(client_secret) + ')' if client_secret else 'NOT SET'}")
    print(f"  {META_REDIRECT_URI_ENV}:  {redirect_uri if redirect_uri != DEFAULT_REDIRECT_URI else redirect_uri + ' (default)'}")
    print()

    expected_redirect = "https://trailing-florist-runway.ngrok-free.dev/oauth/callback"
    if redirect_uri == expected_redirect:
        print(f"  [OK] Redirect URI matches expected: {expected_redirect}")
    else:
        print(f"  [MISMATCH] Configured redirect URI is: {redirect_uri}")
        print(f"             Expected (per Meta app settings): {expected_redirect}")
        print(f"             Set {META_REDIRECT_URI_ENV} if you want the OAuth flow to use the ngrok URI.")
    print()

    # ---- Secure token prompt ----
    print("Paste the dashboard-generated access token (input hidden).")
    token = getpass.getpass("Access token: ").strip()

    if not token:
        print("ERROR: No token provided.")
        return 1

    print(f"  Token received ({len(token)} chars, {mask(token)}).")
    print()

    # ---- Graph API /me call ----
    print(f"Calling GET {GRAPH_ME_URL} with fields={REQUESTED_FIELDS} ...")
    try:
        with httpx.Client(timeout=TIMEOUT_SECONDS) as client:
            response = client.get(
                GRAPH_ME_URL,
                params={"fields": REQUESTED_FIELDS, "access_token": token},
            )
    except httpx.HTTPError as e:
        print(f"ERROR: Network request failed: {type(e).__name__}")
        return 1

    print()
    print("Result:")
    print(f"  HTTP status: {response.status_code}")

    if response.status_code == 200:
        try:
            data = response.json()
        except json.JSONDecodeError:
            print("  ERROR: 200 response but body was not valid JSON.")
            return 1
        ig_id = data.get("id")
        username = data.get("username")
        print(f"  Instagram ID: {ig_id}")
        print(f"  Username:     {username}")
        print()
        print("Token is valid and can identify the connected Instagram account.")
    else:
        # Print the API error message but make sure the token value itself
        # (which Meta echoes in some error contexts) never appears.
        try:
            err = response.json()
            message = err.get("error", {}).get("message", "(no message)")
            error_type = err.get("error", {}).get("type", "(no type)")
            code = err.get("error", {}).get("code", "(no code)")
        except json.JSONDecodeError:
            message = "(non-JSON response body)"
            error_type = "-"
            code = "-"
        # Scrub the token out of any echoed message just in case
        message = message.replace(token, "[REDACTED]")
        print(f"  Error type: {error_type}")
        print(f"  Error code: {code}")
        print(f"  Message:    {message}")
        print()
        print("Token was rejected. Common causes:")
        print("  - Token expired or was revoked")
        print("  - App is in Development Mode and user is not an Instagram Tester")
        print("  - Token was generated for the wrong Meta app")
        return 1

    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\nCancelled.")
        sys.exit(130)
