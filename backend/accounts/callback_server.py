"""Local HTTP callback server for Instagram OAuth flow.

This module provides a local HTTP server that handles the OAuth callback
from Instagram Login. It runs on localhost:8081 by default.

The server:
1. Receives the OAuth callback with code and state parameters
2. Verifies the state parameter against the SQLite state store
3. Exchanges the code for a long-lived access token
4. Returns the result to the calling application

Usage:
    python -m backend.accounts.callback_server

Or programmatically:
    with CallbackServer(port=8081) as server:
        result = server.wait_for_callback(timeout=120)
"""

import html
import http.server
import mimetypes
import socketserver
import threading
import json
import time
from datetime import datetime
from typing import Optional, Dict, Any, Callable
from dataclasses import dataclass
from urllib.parse import parse_qs, urlparse
from pathlib import Path

import sys
sys.path.insert(0, str(Path(__file__).parent.parent.parent))


@dataclass
class OAuthCallbackResult:
    """Result from OAuth callback handling."""
    success: bool
    access_token: Optional[str] = None
    refresh_token: Optional[str] = None
    expires_in: Optional[int] = None
    error_message: Optional[str] = None
    user_id: Optional[str] = None
    username: Optional[str] = None


class CallbackHandler(http.server.BaseHTTPRequestHandler):
    """HTTP request handler for OAuth callback."""

    # Class-level callback for result delivery
    on_callback: Optional[Callable[[OAuthCallbackResult], None]] = None

    # Configurable paths for production use
    db_path: str = "data/accounts.db"
    state_store = None  # If set, used instead of get_state_store()
    media_publish_dir: Path = Path("media/uploads/publish")

    def log_message(self, format, *args):
        """Suppress default logging."""
        pass

    def _serve_published_media(self, rel_path: str, head_only: bool = False) -> None:
        """Serve staged Reel/media files safely under /media/<filename> for ngrok hosting."""
        safe_name = Path(rel_path).name
        if not safe_name or safe_name != rel_path or safe_name.startswith("."):
            self.send_error(403, "Forbidden")
            return

        base_dir = self.media_publish_dir.resolve()
        target = (base_dir / safe_name).resolve()
        if target.parent != base_dir or not target.exists() or not target.is_file():
            self.send_error(404, "Media not found")
            return

        if target.suffix.lower() not in {".mp4", ".mov", ".jpg", ".jpeg", ".png"}:
            self.send_error(403, "Unsupported media type")
            return

        content_type, _ = mimetypes.guess_type(str(target))
        content_type = content_type or "application/octet-stream"
        file_size = target.stat().st_size

        range_header = self.headers.get("Range")
        start = 0
        end = file_size - 1
        status = 200

        if range_header and range_header.startswith("bytes="):
            try:
                byte_range = range_header.split("=", 1)[1].split(",")[0].strip()
                start_str, end_str = byte_range.split("-", 1)
                start = int(start_str) if start_str else 0
                end = int(end_str) if end_str else file_size - 1
                if start < 0 or end >= file_size or start > end:
                    self.send_error(416, "Requested Range Not Satisfiable")
                    return
                status = 206
            except ValueError:
                self.send_error(400, "Invalid Range header")
                return

        length = end - start + 1
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(length))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("ngrok-skip-browser-warning", "true")
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{file_size}")
        self.end_headers()

        if head_only:
            return

        with open(target, "rb") as f:
            f.seek(start)
            remaining = length
            while remaining > 0:
                chunk = f.read(min(65536, remaining))
                if not chunk:
                    break
                self.wfile.write(chunk)
                remaining -= len(chunk)

    def do_HEAD(self):
        """Handle HEAD requests for staged Reel media URLs."""
        parsed_url = urlparse(self.path)
        if parsed_url.path.startswith("/media/"):
            rel_path = parsed_url.path[len("/media/"):]
            self._serve_published_media(rel_path, head_only=True)
            return
        self.send_error(404, "Not Found")

    def do_GET(self):
        """Handle GET requests (OAuth callback and staged Reel media)."""
        parsed_url = urlparse(self.path)

        if parsed_url.path.startswith('/media/'):
            rel_path = parsed_url.path[len('/media/'):]
            self._serve_published_media(rel_path, head_only=False)
            return

        if parsed_url.path != '/oauth/callback':
            self.send_error(404, "Not Found")
            return

        # Parse query parameters
        params = parse_qs(parsed_url.query)

        # Build result from parameters
        result = self._process_callback(
            params,
            state_store=self.state_store,
            db_path=self.db_path
        )

        # Send response to user
        self._send_response(result)

        # Call the registered callback handler
        if self.on_callback:
            self.on_callback(result)

    def _process_callback(self, params: Dict, state_store=None, db_path="data/accounts.db") -> OAuthCallbackResult:
        """Process the OAuth callback parameters.

        Uses AccountService.complete_connection() for proper account persistence
        with encrypted token storage.

        Args:
            params: Query parameters from callback URL.
            state_store: Optional state store instance (for testing).
            db_path: Path to accounts database (for testing).

        Returns:
            OAuthCallbackResult with token info or error.
        """
        from .oauth_state_store import get_state_store
        from .account_service import AccountService
        from . import config as config_module

        # Get error parameters
        error = params.get('error', [None])[0]
        error_description = params.get('error_description', [None])[0]

        if error:
            return OAuthCallbackResult(
                success=False,
                error_message=f"OAuth error: {error} - {error_description or ''}"
            )

        # Get code and state
        code = params.get('code', [None])[0]
        state = params.get('state', [None])[0]

        if not code or not state:
            return OAuthCallbackResult(
                success=False,
                error_message="Missing code or state parameter"
            )

        # Validate code and state parameters
        if not code or not state:
            return OAuthCallbackResult(
                success=False,
                error_message="Missing code or state parameter"
            )

        try:
            # Get OAuth config from environment - use module function to allow patching
            oauth_config = config_module.get_oauth_config()

            if not oauth_config:
                return OAuthCallbackResult(
                    success=False,
                    error_message="OAuth not configured - check META_CLIENT_ID and META_CLIENT_SECRET environment variables"
                )

            # Create AccountService with the config
            account_service = AccountService(db_path=db_path, oauth_config=oauth_config)

            # Use complete_connection for proper account persistence with encrypted tokens.
            # The state validation happens atomically inside complete_connection() via
            # OAuthStateStore.get_state() which uses SQLite IMMEDIATE transactions to
            # ensure single-use semantics and prevent race conditions.
            validation_result = account_service.complete_connection(code, state)

            if validation_result.valid:
                profile = validation_result.account_profile
                # Get the account from database to retrieve decrypted tokens
                from .database import AccountsDatabase
                db = AccountsDatabase(db_path)
                account = db.get_by_handle(profile.handle) if profile else None

                # Get decrypted tokens
                access_token = None
                refresh_token = None
                expires_in = None
                if account:
                    tokens = account_service.get_access_tokens(account)
                    access_token = tokens.get('access_token')
                    refresh_token = tokens.get('refresh_token')
                    # Calculate expires_in as seconds until token expires from now
                    if account.token_expires_at:
                        expires_in = int((account.token_expires_at - datetime.now()).total_seconds())

                username = None
                user_id = None
                if profile:
                    user_id = profile.instagram_user_id
                    username = profile.config.get('username') if profile.config else None

                return OAuthCallbackResult(
                    success=True,
                    access_token=access_token,
                    refresh_token=refresh_token,
                    expires_in=expires_in,
                    user_id=user_id,
                    username=username,
                )
            else:
                return OAuthCallbackResult(
                    success=False,
                    error_message=validation_result.error_message
                )

        except Exception as e:
            return OAuthCallbackResult(
                success=False,
                error_message=str(e)
            )

    def _send_response(self, result: OAuthCallbackResult):
        """Send HTTP response indicating callback completion."""
        if result.success:
            html = f"""
            <!DOCTYPE html>
            <html>
            <head>
                <title>Instagram Login Complete</title>
                <style>
                    body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
                           display: flex; justify-content: center; align-items: center;
                           height: 100vh; margin: 0; background: #f5f5f5; }}
                    .container {{ text-align: center; padding: 40px; background: white;
                                border-radius: 12px; box-shadow: 0 2px 10px rgba(0,0,0,0.1);
                                max-width: 400px; }}
                    h1 {{ color: #262626; margin-top: 0; }}
                    .success {{ color: #2563eb; font-size: 48px; margin-bottom: 16px; }}
                    .close {{ color: #65676c; margin-top: 20px; cursor: pointer;
                            font-size: 14px; text-decoration: underline; }}
                    .close:hover {{ color: #2563eb; }}
                </style>
            </head>
            <body>
                <div class="container">
                    <div class="success">✓</div>
                    <h1>Login Successful!</h1>
                    <p>You have been successfully connected to Instagram.</p>
                    <p>You can close this window and return to your application.</p>
                    <div class="close" onclick="window.close()">Click to close window</div>
                </div>
                <script>
                    // Auto-close after 3 seconds
                    setTimeout(function() {{
                        window.close();
                    }}, 3000);
                </script>
            </body>
            </html>
            """
            self.send_response(200)
            self.send_header('Content-type', 'text/html')
            self.end_headers()
            self.wfile.write(html.encode())
        else:
            html = f"""
            <!DOCTYPE html>
            <html>
            <head>
                <title>Instagram Login Error</title>
                <style>
                    body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
                           display: flex; justify-content: center; align-items: center;
                           height: 100vh; margin: 0; background: #f5f5f5; }}
                    .container {{ text-align: center; padding: 40px; background: white;
                                border-radius: 12px; box-shadow: 0 2px 10px rgba(0,0,0,0.1);
                                max-width: 400px; }}
                    h1 {{ color: #cc2d3a; margin-top: 0; }}
                    .error {{ color: #cc2d3a; font-size: 48px; margin-bottom: 16px; }}
                    pre {{ background: #f0f0f0; padding: 16px; border-radius: 8px;
                         text-align: left; font-size: 14px; overflow: auto; }}
                </style>
            </head>
            <body>
                <div class="container">
                    <div class="error">✗</div>
                    <h1>Login Failed</h1>
                    <p>There was an error connecting to Instagram:</p>
                    <pre>{html.escape(result.error_message or 'Unknown error')}</pre>
                    <p>You can close this window and try again.</p>
                </div>
            </body>
            </html>
            """
            self.send_response(400)
            self.send_header('Content-type', 'text/html')
            self.end_headers()
            self.wfile.write(html.encode())


class ThreadedTCPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    """Threaded HTTP server for handling concurrent requests."""
    allow_reuse_address = True


class CallbackServer:
    """Context manager for the OAuth callback server.

    Usage:
        with CallbackServer(port=8081) as server:
            result = server.wait_for_callback(timeout=120)
            if result.success:
                print(f"Connected as {result.username}")
    """

    def __init__(self, host: str = "localhost", port: int = 8081):
        """Initialize the callback server.

        Args:
            host: Host to bind to (default: localhost).
            port: Port to listen on (default: 8081).
        """
        self.host = host
        self.port = port
        self.server: Optional[ThreadedTCPServer] = None
        self._thread: Optional[threading.Thread] = None
        self._result: Optional[OAuthCallbackResult] = None
        self._result_event = threading.Event()

    def __enter__(self):
        """Start the server."""
        self.start()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        """Stop the server."""
        self.stop()
        return False

    def start(self):
        """Start the HTTP server in a background thread."""
        self.server = ThreadedTCPServer((self.host, self.port), CallbackHandler)

        # Set up callback handler
        CallbackHandler.on_callback = self._handle_result

        self._thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self._thread.start()

        print(f"Callback server started at http://{self.host}:{self.port}")
        print(f"Waiting for OAuth callback on /oauth/callback...")

    def stop(self):
        """Stop the HTTP server."""
        if self.server:
            self.server.shutdown()
            self.server.server_close()
            print("Callback server stopped")

    def _handle_result(self, result: OAuthCallbackResult):
        """Handle OAuth callback result.

        Args:
            result: The OAuth callback result.
        """
        self._result = result
        self._result_event.set()

    def wait_for_callback(self, timeout: Optional[float] = None) -> OAuthCallbackResult:
        """Wait for OAuth callback.

        Args:
            timeout: Maximum time to wait in seconds (None = wait forever).

        Returns:
            OAuthCallbackResult with token info or error.
        """
        if self._result_event.wait(timeout=timeout):
            return self._result

        return OAuthCallbackResult(
            success=False,
            error_message="Timeout waiting for OAuth callback"
        )

    @property
    def callback_url(self) -> str:
        """Get the full callback URL."""
        return f"http://{self.host}:{self.port}/oauth/callback"


def main():
    """Run the callback server."""
    import argparse

    parser = argparse.ArgumentParser(description="Instagram OAuth Callback Server")
    parser.add_argument("--port", type=int, default=8081, help="Port to listen on")
    parser.add_argument("--host", default="localhost", help="Host to bind to")

    args = parser.parse_args()

    print("=" * 60)
    print("Instagram OAuth Callback Server")
    print("=" * 60)
    print(f"Listening on: http://{args.host}:{args.port}/oauth/callback")
    print("Press Ctrl+C to stop")
    print()

    server = CallbackServer(host=args.host, port=args.port)

    try:
        with server:
            while True:
                time.sleep(1)
    except KeyboardInterrupt:
        print("\nShutting down...")
        server.stop()


if __name__ == "__main__":
    main()