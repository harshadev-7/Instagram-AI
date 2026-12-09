"""Unified Multi-Account Instagram AI Monitoring Dashboard.

Aggregates account connection health, allocated Reel folders & editing profiles,
publishing & scheduling pipelines, pending human approvals, comment monitoring,
media previews, and safety controls (STOP / Kill Switch) into one local web UI.

Run from project root:
  .venv\\Scripts\\python.exe dashboard/app.py --port 8080
"""

from __future__ import annotations

import argparse
from datetime import datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
from pathlib import Path
import socket
import sqlite3
import sys
import threading
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs, urlparse

import yaml

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.agent.skills_bridge import SkillsToolkit  # noqa: E402
from backend.common.env import load_project_env  # noqa: E402
from backend.source_manager.stock_sourcer import StockVideoSourcer  # noqa: E402

load_project_env()

DASHBOARD_DIR = Path(__file__).resolve().parent
DATA_DIR = PROJECT_ROOT / "data"
MEDIA_DIR = PROJECT_ROOT / "media"
CONFIG_PATH = PROJECT_ROOT / "config" / "accounts.yaml"
STOP_FILE = PROJECT_ROOT / "STOP"
KILL_SWITCH_FILE = DATA_DIR / "KILL_SWITCH"
PENDING_APPROVALS_FILE = DATA_DIR / "pending_approvals.jsonl"
AGENT_ACTIVITY_FILE = DATA_DIR / "agent_activity.jsonl"
VIDEO_EXTS = {".mp4", ".mov", ".webm", ".mkv", ".avi"}
_BG_RUNS: Dict[str, str] = {}


def _port_open(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=0.5):
            return True
    except OSError:
        return False


def _query_db(db_path: Path, sql: str, params: tuple = ()) -> List[Dict[str, Any]]:
    if not db_path.exists():
        return []
    conn: Optional[sqlite3.Connection] = None
    try:
        conn = sqlite3.connect(str(db_path))
        conn.row_factory = sqlite3.Row
        rows = conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]
    except sqlite3.Error:
        return []
    finally:
        if conn is not None:
            conn.close()


def _load_yaml_config() -> Dict[str, Any]:
    if not CONFIG_PATH.exists():
        return {}
    try:
        return yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8")) or {}
    except Exception:
        return {}


def _list_media_files(directory: Path, rel_root: Path) -> List[Dict[str, Any]]:
    if not directory.exists():
        return []
    items: List[Dict[str, Any]] = []
    for path in sorted(directory.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
        if not path.is_file() or path.suffix.lower() not in VIDEO_EXTS:
            continue
        stat = path.stat()
        rel_path = path.relative_to(rel_root).as_posix()
        items.append(
            {
                "name": path.name,
                "rel_path": rel_path,
                "size_mb": round(stat.st_size / (1024 * 1024), 2),
                "modified_at": datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="seconds"),
            }
        )
    return items


def _read_agent_activity(limit: int = 50) -> List[Dict[str, Any]]:
    if not AGENT_ACTIVITY_FILE.exists():
        return []
    records: List[Dict[str, Any]] = []
    for line in AGENT_ACTIVITY_FILE.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            records.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return list(reversed(records[-limit:]))


def _read_app_yaml() -> Dict[str, Any]:
    app_cfg = PROJECT_ROOT / "config" / "app.yaml"
    if not app_cfg.exists():
        return {}
    try:
        return yaml.safe_load(app_cfg.read_text(encoding="utf-8")) or {}
    except Exception:
        return {}


def _read_pending_approvals() -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    if PENDING_APPROVALS_FILE.exists():
        for idx, line in enumerate(PENDING_APPROVALS_FILE.read_text(encoding="utf-8").splitlines()):
            line = line.strip()
            if not line:
                continue
            try:
                record = json.loads(line)
                record.setdefault("_source", "pending_approvals.jsonl")
                record.setdefault("_index", idx)
                if "status" not in record:
                    record["status"] = "approved" if record.get("approved") else "pending_approval"
                items.append(record)
            except json.JSONDecodeError:
                continue

    comment_approvals = _query_db(
        DATA_DIR / "comments" / "comments.db",
        """
        SELECT request_id, comment_id, media_id, comment_text, author_username,
               account_id, reply_draft, bucket, ai_confidence, priority, status, requested_at
        FROM approval_requests
        ORDER BY requested_at DESC
        LIMIT 50
        """,
    )
    for row in comment_approvals:
        row["_source"] = "comments.db"
        items.append(row)

    workflow_gates = _query_db(
        DATA_DIR / "integration.db",
        """
        SELECT g.id, g.workflow_id, g.gate_type, g.decision, g.decided_by,
               g.decided_at, g.created_at, w.target_account, w.status AS workflow_status,
               w.final_output_path
        FROM approval_gates g
        LEFT JOIN integration_workflows w ON w.workflow_id = g.workflow_id
        ORDER BY g.created_at DESC
        LIMIT 50
        """,
    )
    for row in workflow_gates:
        row["_source"] = "integration.db"
        items.append(row)

    return items


def _read_agent_activity(limit: int = 50) -> List[Dict[str, Any]]:
    if not AGENT_ACTIVITY_FILE.exists():
        return []
    records: List[Dict[str, Any]] = []
    for line in AGENT_ACTIVITY_FILE.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            records.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return list(reversed(records[-limit:]))


def _read_app_yaml() -> Dict[str, Any]:
    app_cfg = PROJECT_ROOT / "config" / "app.yaml"
    if not app_cfg.exists():
        return {}
    try:
        return yaml.safe_load(app_cfg.read_text(encoding="utf-8")) or {}
    except Exception:
        return {}


def _read_logs(limit: int = 80) -> List[Dict[str, Any]]:
    candidates: List[Path] = []
    logs_dir = PROJECT_ROOT / "logs"
    if logs_dir.exists():
        candidates.extend(sorted(logs_dir.glob("*.log"), key=lambda p: p.stat().st_mtime, reverse=True))
    candidates.extend(sorted(PROJECT_ROOT.glob("*.log"), key=lambda p: p.stat().st_mtime, reverse=True))

    output: List[Dict[str, Any]] = []
    seen = set()
    for log_path in candidates[:4]:
        if log_path in seen:
            continue
        seen.add(log_path)
        try:
            lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()[-limit:]
        except OSError:
            continue
        output.append({"file": str(log_path.relative_to(PROJECT_ROOT)).replace("\\", "/"), "lines": lines})
    return output


def build_overview_payload() -> Dict[str, Any]:
    """Collect unified state across YAML config, SQLite DBs, media dirs, and safety gates."""
    yaml_cfg = _load_yaml_config()
    yaml_accounts: Dict[str, Dict[str, Any]] = yaml_cfg.get("accounts", {}) or {}
    global_cfg: Dict[str, Any] = yaml_cfg.get("global", {}) or {}

    # Safe explicit column projection — never select access_token or refresh_token
    db_accounts = _query_db(
        DATA_DIR / "accounts.db",
        """
        SELECT id, handle, display_name, instagram_user_id, account_status,
               token_expires_at, last_validated_at, connection_error,
               permissions, account_type, media_count, follower_count,
               created_at, updated_at
        FROM instagram_accounts
        ORDER BY created_at DESC
        """,
    )
    db_by_handle = {str(a.get("handle", "")).lstrip("@").lower(): a for a in db_accounts}

    pub_jobs = _query_db(
        DATA_DIR / "publishing.db",
        """
        SELECT job_uuid, target_account, processed_path, caption, ig_user_id,
               creation_id, status, attempt, max_retries, error_code, error_message,
               uploaded_media_url, media_permalink, instagram_media_id,
               created_at, started_at, completed_at, scheduled_publish_time, platform
        FROM publishing_jobs
        ORDER BY id DESC
        LIMIT 100
        """,
    )
    sched_jobs = _query_db(
        DATA_DIR / "scheduler.db",
        """
        SELECT job_uuid, target_account, processed_path, caption, scheduled_time,
               actual_start_time, completed_at, status, attempt, error_message,
               media_permalink, instagram_media_id, account_validated, created_at
        FROM scheduler_jobs
        ORDER BY id DESC
        LIMIT 100
        """,
    )
    comments = _query_db(
        DATA_DIR / "comments" / "comments.db",
        """
        SELECT id, graph_comment_id, media_id, text, author_username, timestamp,
               status, bucket, classification_confidence, reply_draft, reply_status,
               flagged, account_id, created_at
        FROM comments
        ORDER BY created_at DESC
        LIMIT 100
        """,
    )
    workflows = _query_db(
        DATA_DIR / "integration.db",
        """
        SELECT workflow_id, state, status, target_account, content_keywords,
               content_category, final_output_path, error_message, test_mode,
               created_at, updated_at, completed_at
        FROM integration_workflows
        ORDER BY id DESC
        LIMIT 50
        """,
    )

    approvals = _read_pending_approvals()
    agent_activity = _read_agent_activity()
    sources = _query_db(
        DATA_DIR / "source_manager.db",
        """
        SELECT uuid, source_url, platform, target_account, rights_status,
               acquisition_method, acquisition_status, rights_notes, local_path, created_at
        FROM video_sources
        ORDER BY id DESC
        LIMIT 50
        """,
    )
    skills_inventory = SkillsToolkit(PROJECT_ROOT).inventory()
    stock_readiness = StockVideoSourcer(str(DATA_DIR / "source_manager.db")).readiness()
    app_yaml = _read_app_yaml()

    merged_accounts: List[Dict[str, Any]] = []
    seen_handles = set()

    for key, cfg in yaml_accounts.items():
        handle = str(cfg.get("handle") or key).lstrip("@")
        norm = handle.lower()
        seen_handles.add(norm)
        db_row = db_by_handle.get(norm, {})

        input_dir_cfg = cfg.get("content_dir") or f"media/input/{handle}"
        input_dir = PROJECT_ROOT / input_dir_cfg
        output_dir = MEDIA_DIR / "output" / handle
        input_files = _list_media_files(input_dir, MEDIA_DIR)
        output_files = _list_media_files(output_dir, MEDIA_DIR)

        acct_pub_jobs = [j for j in pub_jobs if str(j.get("target_account", "")).lstrip("@").lower() == norm]
        acct_sched_jobs = [j for j in sched_jobs if str(j.get("target_account", "")).lstrip("@").lower() == norm]

        merged_accounts.append(
            {
                "config_key": key,
                "handle": handle,
                "configured": True,
                "enabled": cfg.get("enabled", True),
                "niche": cfg.get("niche", "general"),
                "edit_style": cfg.get("edit_style") or "default",
                "target_duration": cfg.get("target_duration", 15.0),
                "content_dir": str(input_dir_cfg).replace("\\", "/"),
                "daily_post_cap": cfg.get("daily_post_cap", 1),
                "posting_times": cfg.get("posting_times", []),
                "auto_approve": bool(cfg.get("auto_approve", False)),
                "auto_source": cfg.get("auto_source", ["local_clips", "pexels", "pixabay", "ai_visual"]),
                "source_queries": cfg.get("source_queries", []),
                "add_captions": bool(cfg.get("add_captions", False)),
                "agent_running": _BG_RUNS.get(norm) == "running",
                "instagram_user_id": db_row.get("instagram_user_id") or cfg.get("instagram_user_id") or "",
                "account_status": db_row.get("account_status") or "not_in_db",
                "token_expires_at": db_row.get("token_expires_at"),
                "last_validated_at": db_row.get("last_validated_at"),
                "connection_error": db_row.get("connection_error"),
                "follower_count": db_row.get("follower_count"),
                "media_count": db_row.get("media_count"),
                "input_clips_count": len(input_files),
                "output_reels_count": len(output_files),
                "latest_output_reel": output_files[0] if output_files else None,
                "input_files": input_files[:10],
                "output_files": output_files[:10],
                "publishing_jobs_count": len(acct_pub_jobs),
                "scheduled_jobs_count": len(acct_sched_jobs),
            }
        )

    legacy_db_accounts = [row for norm, row in db_by_handle.items() if norm not in seen_handles]

    general_outputs = _list_media_files(MEDIA_DIR / "output", MEDIA_DIR)
    staged_publish = _list_media_files(MEDIA_DIR / "uploads" / "publish", MEDIA_DIR)

    kill_switch_active = KILL_SWITCH_FILE.exists()
    kill_switch_reason = ""
    if kill_switch_active:
        try:
            kill_switch_reason = KILL_SWITCH_FILE.read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            kill_switch_reason = "Active"

    connected_count = sum(1 for a in merged_accounts if a["account_status"] == "connected")
    enabled_count = sum(1 for a in merged_accounts if a["enabled"])
    pending_approval_count = sum(
        1
        for item in approvals
        if item.get("status") in ("pending_approval", "pending")
        or (item.get("_source") == "integration.db" and not item.get("decision"))
    )

    return {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "system": {
            "stop_file_active": STOP_FILE.exists(),
            "kill_switch_active": kill_switch_active,
            "kill_switch_reason": kill_switch_reason,
            "dry_run_global": bool(global_cfg.get("dry_run", False)),
            "port_8081_callback_online": _port_open("127.0.0.1", 8081),
            "meta_config_id": os.environ.get("META_CONFIG_ID", ""),
            "meta_redirect_uri": os.environ.get("META_REDIRECT_URI", ""),
            "storage_type": os.environ.get("INSTAGRAM_STORAGE_TYPE", "local_ngrok"),
            "storage_base_url": os.environ.get("INSTAGRAM_STORAGE_BASE_URL", ""),
            "meta_client_configured": bool(
                os.environ.get("META_CLIENT_ID") and os.environ.get("META_CLIENT_SECRET")
            ),
            "ytdlp_enabled_config": bool((app_yaml.get("yt_dlp") or {}).get("enabled", False)),
            "gemini_configured": bool(os.environ.get("GEMINI_API_KEY", "").strip()),
            "openai_configured": bool(os.environ.get("OPENAI_API_KEY", "").strip()),
        },
        "sourcing": {
            **stock_readiness,
            "sources_count": len(sources),
            "ai_reels_generated": len(agent_activity),
        },
        "skills_and_agents": skills_inventory,
        "sources": sources,
        "agent_activity": agent_activity,
        "summary": {
            "configured_accounts": len(merged_accounts),
            "enabled_accounts": enabled_count,
            "connected_accounts": connected_count,
            "pending_approvals": pending_approval_count,
            "publishing_jobs": len(pub_jobs),
            "scheduled_jobs": len(sched_jobs),
            "comments_tracked": len(comments),
            "workflows_tracked": len(workflows),
        },
        "accounts": merged_accounts,
        "legacy_db_accounts": legacy_db_accounts,
        "publishing_jobs": pub_jobs,
        "scheduler_jobs": sched_jobs,
        "approvals": approvals,
        "comments": comments,
        "workflows": workflows,
        "media": {
            "general_outputs": general_outputs[:20],
            "staged_publish": staged_publish[:20],
        },
        "logs": _read_logs(),
    }


def _update_pending_approval_decision(index: int, decision: str) -> bool:
    if not PENDING_APPROVALS_FILE.exists():
        return False
    lines = PENDING_APPROVALS_FILE.read_text(encoding="utf-8").splitlines()
    if index < 0 or index >= len(lines):
        return False
    try:
        record = json.loads(lines[index])
    except json.JSONDecodeError:
        return False
    record["status"] = "approved" if decision == "approve" else "rejected"
    record["approved"] = decision == "approve"
    record["decided_at"] = datetime.now().isoformat(timespec="seconds")
    lines[index] = json.dumps(record)
    PENDING_APPROVALS_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return True


def _update_comment_approval(request_id: str, decision: str) -> bool:
    db_path = DATA_DIR / "comments" / "comments.db"
    if not db_path.exists():
        return False
    now = datetime.now().isoformat(timespec="seconds")
    conn = sqlite3.connect(str(db_path))
    try:
        if decision == "approve":
            cur = conn.execute(
                "UPDATE approval_requests SET status = 'approved', approved_by = 'dashboard', approved_at = ? WHERE request_id = ?",
                (now, request_id),
            )
        else:
            cur = conn.execute(
                "UPDATE approval_requests SET status = 'rejected', rejected_by = 'dashboard', rejected_at = ?, rejection_reason = 'Rejected in dashboard' WHERE request_id = ?",
                (now, request_id),
            )
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


class DashboardHandler(BaseHTTPRequestHandler):
    """HTTP handler serving the dashboard SPA, JSON APIs, safety controls, and media previews."""

    def log_message(self, format: str, *args: Any) -> None:
        return

    def _send_json(self, payload: Any, status: int = 200) -> None:
        raw = json.dumps(payload, indent=2).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _send_html(self, path: Path) -> None:
        if not path.exists():
            self._send_json({"error": "dashboard/index.html missing"}, status=404)
            return
        raw = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _serve_video(self, rel_path: str) -> None:
        cleaned = rel_path.lstrip("/").replace("\\", "/")
        candidate = (MEDIA_DIR / cleaned).resolve()
        media_root = MEDIA_DIR.resolve()
        if not candidate.is_relative_to(media_root) or not candidate.is_file():
            self._send_json({"error": "Media file not found"}, status=404)
            return
        mime, _ = mimetypes.guess_type(str(candidate))
        content_type = mime or "application/octet-stream"
        data = candidate.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Accept-Ranges", "bytes")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path in ("/", "/index.html"):
            self._send_html(DASHBOARD_DIR / "index.html")
            return
        if parsed.path == "/api/health":
            self._send_json({"status": "ok", "timestamp": datetime.now().isoformat(timespec="seconds")})
            return
        if parsed.path == "/api/overview":
            self._send_json(build_overview_payload())
            return
        if parsed.path == "/api/accounts":
            data = build_overview_payload()
            self._send_json({"accounts": data["accounts"], "legacy_db_accounts": data["legacy_db_accounts"]})
            return
        if parsed.path == "/video":
            qs = parse_qs(parsed.query)
            rel = (qs.get("path") or [""])[0]
            self._serve_video(rel)
            return
        self._send_json({"error": "Not found"}, status=HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        length = int(self.headers.get("Content-Length") or 0)
        body_raw = self.rfile.read(length) if length > 0 else b"{}"
        try:
            body = json.loads(body_raw.decode("utf-8") or "{}")
        except json.JSONDecodeError:
            self._send_json({"error": "Invalid JSON body"}, status=400)
            return

        if parsed.path == "/api/control/stop":
            action = body.get("action")
            if action == "stop":
                STOP_FILE.write_text(f"STOP requested from dashboard at {datetime.now().isoformat()}\n", encoding="utf-8")
                self._send_json({"ok": True, "stop_file_active": True})
                return
            if action == "clear":
                if STOP_FILE.exists():
                    STOP_FILE.unlink()
                if KILL_SWITCH_FILE.exists():
                    KILL_SWITCH_FILE.unlink()
                self._send_json({"ok": True, "stop_file_active": False, "kill_switch_active": False})
                return
            self._send_json({"error": "Unknown control action"}, status=400)
            return

        if parsed.path == "/api/approvals/decide":
            source = body.get("source")
            decision = body.get("decision")
            if decision not in ("approve", "reject"):
                self._send_json({"error": "decision must be 'approve' or 'reject'"}, status=400)
                return
            if source == "pending_approvals.jsonl":
                ok = _update_pending_approval_decision(int(body.get("index", -1)), decision)
                self._send_json({"ok": ok}, status=200 if ok else 404)
                return
            if source == "comments.db":
                ok = _update_comment_approval(str(body.get("request_id", "")), decision)
                self._send_json({"ok": ok}, status=200 if ok else 404)
                return
            self._send_json({"error": "Unsupported approval source"}, status=400)
            return

        if parsed.path == "/api/agent/run":
            account = str(body.get("account") or "").lstrip("@").lower()
            dry_run = bool(body.get("dry_run", False))
            if STOP_FILE.exists() or KILL_SWITCH_FILE.exists():
                self._send_json({"error": "STOP or KILL_SWITCH active; clear first"}, status=409)
                return
            if not account:
                self._send_json({"error": "account is required"}, status=400)
                return
            if _BG_RUNS.get(account) == "running":
                self._send_json({"ok": True, "already_running": True, "account": account})
                return

            def _run_job() -> None:
                import asyncio as _asyncio
                from backend.agent.main import InstagramAgent

                _BG_RUNS[account] = "running"
                try:
                    ag = InstagramAgent(accounts_config_path=str(CONFIG_PATH))
                    ag.dry_run = dry_run
                    _asyncio.run(ag.process_account(account))
                except Exception:
                    pass
                finally:
                    _BG_RUNS[account] = "idle"

            threading.Thread(target=_run_job, daemon=True).start()
            self._send_json({"ok": True, "started": True, "account": account, "dry_run": dry_run}, status=202)
            return

        self._send_json({"error": "Not found"}, status=HTTPStatus.NOT_FOUND)


def create_server(host: str = "127.0.0.1", port: int = 8501) -> ThreadingHTTPServer:
    return ThreadingHTTPServer((host, port), DashboardHandler)


def _bind_with_fallback(host: str, requested_port: int, strict: bool = False) -> ThreadingHTTPServer:
    candidates = [requested_port] if strict else list(
        dict.fromkeys([requested_port, 8501, 8888, 8090, 9090, 5050])
    )
    last_err: Optional[OSError] = None
    for port in candidates:
        try:
            server = create_server(host=host, port=port)
            if port != requested_port:
                print(f"Note: Port {requested_port} unavailable on Windows; using port {port} instead.")
            return server
        except OSError as exc:
            last_err = exc
    raise last_err if last_err else OSError("Unable to bind dashboard server port")


def main() -> int:
    parser = argparse.ArgumentParser(description="Instagram AI Unified Monitoring Dashboard")
    parser.add_argument("--host", default="127.0.0.1", help="Bind address (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8501, help="Port to listen on (default: 8501)")
    parser.add_argument("--strict-port", action="store_true", help="Fail instead of falling back if port is blocked")
    args = parser.parse_args()

    server = _bind_with_fallback(host=args.host, requested_port=args.port, strict=args.strict_port)
    actual_port = server.server_address[1]
    print(f"Instagram AI Unified Dashboard running at http://{args.host}:{actual_port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down dashboard...")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
