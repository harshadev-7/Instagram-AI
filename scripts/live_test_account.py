"""Live connection, API verification, Reel publishing, and comment reply tool.

Supports:
  1. Checking .env + account connection readiness (--status)
  2. Running Meta Unified Login / Instagram OAuth callback flow on localhost:8081 (--oauth)
  3. Saving & validating a Meta Developer Dashboard "Generate token" access token (--save-token)
  4. Read-only live Graph API verification for profile, recent media, and comments (--check-live)
  5. Explicit gated Reel post via ngrok /media/ hosting (--post-reel --yes-publish)
  6. Explicit gated live comment reply check (--comment-test --yes-reply)

Run from project root:
  .venv\\Scripts\\python.exe scripts/live_test_account.py --status
"""

from __future__ import annotations

import argparse
from datetime import datetime
import getpass
from pathlib import Path
import socket
import sys
from typing import Optional

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import os
from backend.accounts import AccountService, AccountStatus, CallbackHandler, CallbackServer
from backend.accounts.config import get_oauth_config
from backend.accounts.oauth_manager import OAuthManager, TokenExpiryChecker
from backend.comments.config import CommentConfig
from backend.comments.ingestion import LiveGraphAPIClient
from backend.publishing.config import PublishingConfig, StorageType
from backend.publishing.database import PublishingDatabase
from backend.publishing.models import JobResult, JobStatus, PublishingJob
from backend.publishing.publisher import InstagramGraphPublisher


def _mask(value: Optional[str], visible: int = 4) -> str:
    if not value:
        return "NOT SET"
    if len(value) <= visible:
        return "****"
    return "****" + value[-visible:]


def _port_in_use(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=1.0):
            return True
    except OSError:
        return False


def _ensure_account_row(service: AccountService, handle: str):
    normalized = handle.lstrip("@").lower()
    existing = service.db.get_by_handle(normalized)
    if existing:
        return existing
    return service.create_account(handle=normalized, display_name=handle.lstrip("@"))


def cmd_status(args: argparse.Namespace) -> int:
    cfg = get_oauth_config()
    pub_cfg = PublishingConfig.load_from_env()
    service = AccountService(db_path=args.db, oauth_config=cfg)
    accounts = service.db.list_all()

    print("=" * 68)
    print("Instagram AI - Live Account & Environment Readiness")
    print("=" * 68)
    print(f"Database path:       {args.db}")
    print(f"META_CLIENT_ID:      {_mask(os.environ.get('META_CLIENT_ID'))}")
    print(f"META_CLIENT_SECRET:  {_mask(os.environ.get('META_CLIENT_SECRET'))}")
    print(f"META_CONFIG_ID:      {os.environ.get('META_CONFIG_ID', 'NOT SET')}")
    print(f"META_REDIRECT_URI:   {os.environ.get('META_REDIRECT_URI', 'NOT SET')}")
    print(f"Storage type:        {pub_cfg.storage.type.value}")
    print(f"Storage base URL:    {pub_cfg.storage.base_url or 'NOT SET'}")
    print(f"Port 8081 active:    {'YES' if _port_in_use('127.0.0.1', 8081) else 'NO (idle)'}")
    print()
    print(f"Accounts in DB ({len(accounts)}):")
    for acc in accounts:
        exp = acc.token_expires_at.isoformat() if acc.token_expires_at else "-"
        err = f" | error={acc.connection_error}" if acc.connection_error else ""
        print(
            f"  - @{acc.handle:<28} status={acc.account_status.value:<14} "
            f"ig_user_id={acc.instagram_user_id or '-':<18} expires={exp}{err}"
        )
    return 0


def cmd_oauth(args: argparse.Namespace) -> int:
    cfg = get_oauth_config()
    if not cfg:
        print("ERROR: META_CLIENT_ID and META_CLIENT_SECRET must be set in .env or environment.")
        return 1

    service = AccountService(db_path=args.db, oauth_config=cfg)
    _ensure_account_row(service, args.handle)

    redirect_uri = str(cfg.redirect_uri)
    auth_url = service.initiate_connection(args.handle, redirect_uri=redirect_uri)

    print("=" * 68)
    print(f"OAuth Connection for @{args.handle}")
    print("=" * 68)
    print(f"Redirect URI: {redirect_uri}")
    if getattr(cfg, "config_id", None):
        print(f"Unified Login Config ID: {cfg.config_id}")
    print("\nOpen this URL in your browser and authorize the account:\n")
    print(auth_url)
    print()

    if args.url_only:
        return 0

    CallbackHandler.db_path = args.db
    server = CallbackServer(host="localhost", port=args.port)
    server.start()
    print(f"CallbackServer listening on http://localhost:{args.port}/oauth/callback (waiting up to {args.timeout}s)...")
    try:
        result = server.wait_for_callback(timeout=float(args.timeout))
    except TimeoutError:
        print(f"TIMED OUT after {args.timeout}s waiting for OAuth callback.")
        server.stop()
        return 1
    except KeyboardInterrupt:
        print("\nCancelled.")
        server.stop()
        return 130
    finally:
        server.stop()

    if not result.success:
        print(f"OAuth callback failed: {result.error_description or result.error}")
        return 1

    validation = service.complete_connection(result.code, result.state)
    if not validation.valid or not validation.account_profile:
        print(f"Connection failed: {validation.error_message}")
        return 1

    prof = validation.account_profile
    print(f"CONNECTED: @{prof.handle} (ig_user_id={prof.instagram_user_id})")
    return 0


def cmd_save_token(args: argparse.Namespace) -> int:
    cfg = get_oauth_config()
    if not cfg:
        print("ERROR: META_CLIENT_ID and META_CLIENT_SECRET must be set in .env or environment.")
        return 1

    print(f"Saving Meta Dashboard token for @{args.handle} into {args.db}")
    raw_token = getpass.getpass("Paste access token (input hidden): ").strip()
    if not raw_token:
        print("ERROR: Empty token.")
        return 1

    oauth_mgr = OAuthManager(cfg)
    final_token = raw_token
    expires_in = 60 * 24 * 3600  # Assume 60 days if already long-lived or unknown

    if not args.skip_exchange:
        try:
            long_info = oauth_mgr.exchange_long_lived_token(raw_token)
            if long_info.access_token:
                final_token = long_info.access_token
                expires_in = long_info.expires_in or expires_in
                print(f"Exchanged token for long-lived token (expires_in={expires_in}s).")
        except Exception as exc:
            print(f"Note: long-lived token exchange skipped/not needed ({exc}); using pasted token directly.")

    try:
        info = oauth_mgr.get_ig_account_info(final_token, fields="id,username,account_type,media_count,followers_count")
    except Exception as exc:
        print(f"ERROR: Token failed Graph API verification: {exc}")
        return 1

    ig_id = str(info.get("id", "")) or args.ig_user_id
    username = info.get("username")
    if not ig_id:
        print("ERROR: Graph API did not return an Instagram user ID. Pass --ig-user-id or check token permissions.")
        return 1

    target_handle = args.handle.lstrip("@").lower()
    if username:
        api_handle = username.lstrip("@").lower()
        if target_handle in ("your_handle", "account_2", "account_3", "account_4"):
            print(f"Using Graph API username '@{api_handle}' instead of placeholder '{args.handle}'.")
            target_handle = api_handle
        elif api_handle != target_handle:
            print(
                f"WARNING: Graph API returned username '@{username}', which differs from requested handle '@{args.handle}'."
            )

    service = AccountService(db_path=args.db, oauth_config=cfg)
    existing_by_id = service.db.get_by_ig_user_id(ig_id)
    if existing_by_id and existing_by_id.handle != target_handle:
        service.db.delete(existing_by_id.id)
    account = _ensure_account_row(service, target_handle)
    account.instagram_user_id = ig_id
    account.access_token = final_token
    account.refresh_token = None
    account.token_expires_at = TokenExpiryChecker.calculate_expires_at(expires_in)
    account.last_validated_at = datetime.now()
    account.account_status = AccountStatus.CONNECTED
    account.connection_error = None
    account.account_type = info.get("account_type") or account.account_type
    account.media_count = info.get("media_count") if info.get("media_count") is not None else account.media_count
    account.follower_count = (
        info.get("followers_count") if info.get("followers_count") is not None else account.follower_count
    )
    service.db.update(account)

    print("SUCCESS: Account verified and token saved encrypted.")
    print(f"  Handle:           @{account.handle}")
    print(f"  IG User ID:       {account.instagram_user_id}")
    print(f"  Token preview:    {_mask(final_token)}")
    print(f"  Expires at:       {account.token_expires_at.isoformat()}")
    return 0


def _load_connected_account(db_path: str, handle: str):
    cfg = get_oauth_config()
    service = AccountService(db_path=db_path, oauth_config=cfg)
    account = service.db.get_by_handle(handle)
    if not account:
        raise RuntimeError(f"Account @{handle} not found in {db_path}")
    if account.account_status != AccountStatus.CONNECTED:
        raise RuntimeError(
            f"Account @{handle} has status '{account.account_status.value}'. Connect it first via --oauth or --save-token."
        )
    try:
        tokens = service.get_access_tokens(account)
    except ValueError as exc:
        raise RuntimeError(
            f"{exc} Re-run: .venv\\Scripts\\python.exe scripts\\live_test_account.py --save-token --handle {handle}"
        ) from exc
    access_token = tokens.get("access_token")
    if not access_token:
        raise RuntimeError(f"No access token stored for @{handle}")
    if not account.instagram_user_id:
        raise RuntimeError(f"No instagram_user_id stored for @{handle}")
    return cfg, account, access_token


def cmd_check_live(args: argparse.Namespace) -> int:
    try:
        cfg, account, token = _load_connected_account(args.db, args.handle)
    except RuntimeError as exc:
        print(f"ERROR: {exc}")
        return 1

    print("=" * 68)
    print(f"Live Graph API Check for @{account.handle} ({account.instagram_user_id})")
    print("=" * 68)

    if cfg:
        try:
            oauth_mgr = OAuthManager(cfg)
            info = oauth_mgr.get_ig_account_info(token)
            if not info or not info.get("id"):
                print(
                    "[FAIL] Profile check failed: stored token rejected or invalid for Instagram Graph API. "
                    "Re-run: .venv\\Scripts\\python.exe scripts\\live_test_account.py --save-token --handle "
                    + account.handle
                )
                return 1
            print(f"[OK] Profile check: username=@{info.get('username')} id={info.get('id')}")
        except Exception as exc:
            print(f"[FAIL] Profile check failed: {exc}")
            return 1

    comment_cfg = CommentConfig(
        instagram_access_token=token,
        instagram_business_account_id=account.instagram_user_id,
    )
    client = LiveGraphAPIClient(comment_cfg)
    client.set_account_token(account.handle, token)

    media_list = client.fetch_recent_media(account.instagram_user_id, account_id=account.handle, limit=args.limit)
    print(f"[OK] Recent media fetched: {len(media_list)}")
    for item in media_list:
        cap = (item.get("caption") or "").replace("\n", " ")[:50]
        print(
            f"  - id={item.get('id')} type={item.get('media_type')} "
            f"ts={item.get('timestamp')} permalink={item.get('permalink') or '-'} caption={cap!r}"
        )

    if args.media_id:
        resp = client.fetch_comments(args.media_id, account_id=account.handle, limit=10)
        print(f"[OK] Live comments on media {args.media_id}: {len(resp.data)}")
        for c in resp.data:
            snippet = (c.get("text") or "").replace("\n", " ")[:60]
            print(f"  - media_id={args.media_id} comment_id={c.get('id')} @{c.get('username')}: {snippet!r}")
    elif media_list:
        found_any = False
        for item in media_list:
            mid = item.get("id")
            if not mid:
                continue
            resp = client.fetch_comments(mid, account_id=account.handle, limit=10)
            if resp.data:
                found_any = True
                print(f"[OK] Live comments on media {mid}: {len(resp.data)}")
                for c in resp.data:
                    snippet = (c.get("text") or "").replace("\n", " ")[:60]
                    print(f"  - media_id={mid} comment_id={c.get('id')} @{c.get('username')}: {snippet!r}")
        if not found_any:
            print(f"[OK] Live comments across {len(media_list)} recent media items: 0")
    else:
        print("No media found to inspect comments on.")
    return 0


def cmd_post_reel(args: argparse.Namespace) -> int:
    if not args.yes_publish:
        print("REFUSED: Live publishing requires explicit --yes-publish confirmation flag.")
        return 2

    video_path = Path(args.video) if args.video else None
    if not args.creation_id and (not video_path or not video_path.exists()):
        print(f"ERROR: Video file not found: {args.video or '(missing --video)'}")
        return 1

    try:
        _, account, token = _load_connected_account(args.db, args.handle)
    except RuntimeError as exc:
        print(f"ERROR: {exc}")
        return 1

    pub_cfg = PublishingConfig.load_from_env()
    temp_server: Optional[CallbackServer] = None
    if pub_cfg.storage.type == StorageType.LOCAL_NGROK and not _port_in_use("127.0.0.1", 8081):
        CallbackHandler.db_path = args.db
        temp_server = CallbackServer(host="localhost", port=8081)
        temp_server.start()
        print("Started temporary CallbackServer on localhost:8081 to serve /media/ for ngrok.")

    try:
        publisher = InstagramGraphPublisher(
            access_token=token,
            ig_user_id=account.instagram_user_id,
            config=pub_cfg,
        )
        video_url = ""
        if args.creation_id:
            creation_id = args.creation_id
            print(f"Resuming existing IG container ID: {creation_id}")
        else:
            print(f"Uploading {video_path} via {pub_cfg.storage.type.value}...")
            video_url = publisher.upload_to_storage(str(video_path))
            print(f"Public Reel URL: {video_url}")

            print("Creating IG Reel media container...")
            container = publisher.create_media_container(
                video_url=video_url,
                caption=args.caption,
                media_type="REELS",
            )
            creation_id = container.id
            print(f"Container ID: {creation_id}")

        print("Waiting for Instagram media processing...")
        publisher.wait_for_processing(creation_id, timeout=args.timeout)

        print("Publishing Reel...")
        published = publisher.publish_media(creation_id)
        info = publisher.get_published_media_info(published.id)
        permalink = info.get("permalink", "")

        try:
            pub_db = PublishingDatabase("data/publishing.db")
            job = PublishingJob(
                job_uuid=f"live_{creation_id}",
                source_uuid=f"manual_{account.handle}_{creation_id}",
                target_account=account.handle,
                processed_path=str(video_path) if video_path else creation_id,
                caption=args.caption,
                ig_user_id=account.instagram_user_id,
                creation_id=creation_id,
                status=JobStatus.PUBLISHED,
                result=JobResult.SUCCESS,
                posted_media_url=video_url or None,
                media_permalink=permalink or None,
                instagram_media_id=published.id,
                completed_at=datetime.now(),
            )
            pub_db.add(job)
        except Exception as db_exc:
            print(f"Note: could not record job to data/publishing.db ({db_exc})")

        print("SUCCESS: Reel published live!")
        print(f"  Media ID:  {published.id}")
        print(f"  Permalink: {permalink or '-'}")
        return 0
    finally:
        if temp_server:
            temp_server.stop()


def cmd_comment_test(args: argparse.Namespace) -> int:
    if not args.yes_reply:
        print("REFUSED: Live comment reply requires explicit --yes-reply confirmation flag.")
        return 2
    if not args.comment_id or not args.reply:
        print("ERROR: Both --comment-id and --reply are required.")
        return 1

    try:
        _, account, token = _load_connected_account(args.db, args.handle)
    except RuntimeError as exc:
        print(f"ERROR: {exc}")
        return 1

    comment_cfg = CommentConfig(
        instagram_access_token=token,
        instagram_business_account_id=account.instagram_user_id,
    )
    client = LiveGraphAPIClient(comment_cfg)
    client.set_account_token(account.handle, token)

    reply_id = client.reply_to_comment(args.comment_id, args.reply, account_id=account.handle)
    print(f"SUCCESS: Posted live reply_id={reply_id} to comment_id={args.comment_id}")
    if args.media_id:
        resp = client.fetch_comments(args.media_id, account_id=account.handle, limit=10)
        print(f"Verified comments on media {args.media_id}: {len(resp.data)} fetched")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Live Instagram Account Verification & Test Tool")
    parser.add_argument("--handle", default="kanki._7", help="Target Instagram handle (default: kanki._7)")
    parser.add_argument("--db", default="data/accounts.db", help="Path to accounts SQLite DB")

    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--status", action="store_true", help="Show .env and DB connection status")
    mode.add_argument("--oauth", action="store_true", help="Run interactive OAuth browser flow on port 8081")
    mode.add_argument("--save-token", action="store_true", help="Securely save & verify Meta Dashboard Generate token")
    mode.add_argument("--check-live", action="store_true", help="Read-only live Graph API profile/media/comments check")
    mode.add_argument("--post-reel", action="store_true", help="Publish an edited Reel live (requires --yes-publish)")
    mode.add_argument("--comment-test", action="store_true", help="Reply to a live comment (requires --yes-reply)")

    parser.add_argument("--url-only", action="store_true", help="Print OAuth URL without binding port 8081")
    parser.add_argument("--port", type=int, default=8081, help="Local callback server port (default: 8081)")
    parser.add_argument("--timeout", type=int, default=180, help="Timeout in seconds (default: 180)")
    parser.add_argument("--skip-exchange", action="store_true", help="Do not exchange pasted token for long-lived token")
    parser.add_argument("--ig-user-id", default="", help="Fallback Instagram user ID if omitted by Graph response")
    parser.add_argument("--limit", type=int, default=5, help="Max media items to inspect in --check-live")
    parser.add_argument("--media-id", default="", help="Optional IG media ID for --check-live or --comment-test")
    parser.add_argument("--video", default="", help="Path to edited MP4 Reel for --post-reel")
    parser.add_argument("--creation-id", default="", help="Existing IG container ID to resume finishing/publishing")
    parser.add_argument("--caption", default="Automated Reel test", help="Caption for --post-reel")
    parser.add_argument("--yes-publish", action="store_true", help="Explicit confirmation for live Reel publish")
    parser.add_argument("--comment-id", default="", help="Comment ID to reply to for --comment-test")
    parser.add_argument("--reply", default="", help="Reply text for --comment-test")
    parser.add_argument("--yes-reply", action="store_true", help="Explicit confirmation for live comment reply")
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    if args.status:
        return cmd_status(args)
    if args.oauth:
        return cmd_oauth(args)
    if args.save_token:
        return cmd_save_token(args)
    if args.check_live:
        return cmd_check_live(args)
    if args.post_reel:
        return cmd_post_reel(args)
    if args.comment_test:
        return cmd_comment_test(args)
    return 1


if __name__ == "__main__":
    sys.exit(main())
