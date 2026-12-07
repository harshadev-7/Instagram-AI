# Phase 2 (T3–T8) Handoff — 2026-12-05

**Purpose:** Complete handoff for a fresh conversation. No code for T3–T8 has been written yet; nothing is partially modified. This document captures everything needed to resume implementation without re-deriving context.

**Instruction source:** Phase 2 assignment (pasted spec, id `726e`): implement T3→T4→T5→T6→T7→T8 in order without approval pauses, run the full test sequence, present final report sections A–H, then **stop — do not start Phase 3**.

---

## 1. Current Project State (verified this session)

- Repo: `D:\Instagram-AI`, branch `main`, HEAD = `08fd6fe` "fix(oauth): harden state validation and concurrency" (the T2 checkpoint commit; 6 files, 2490 insertions).
- `git status`: **52 untracked paths, zero modified tracked files, zero staged files, zero stashes.** The whole `backend/`, `tests/`, `config/`, etc. tree is untracked (project repo was initialized at the T2 commit), so "user changes" = everything untracked. **Do not revert/reset/delete anything.**
- Git user: `harshadev-7`. Commit messages must end with `Co-Authored-By: Claude Code <noreply@anthropic.com>`.
- Verified **no T3–T8 artifacts exist yet**:
  - `backend/common/` — does not exist
  - `tests/publishing/test_publisher.py` — does not exist
  - No resilience test file anywhere in `tests/`
- Verified **no running python/pytest processes** and no dangling background tasks (one zero-length task output `bi4wds9y5.output` from 04:02 is an artifact of the failed compaction, not a running job).
- No lint/type-check config exists (no `pyproject.toml`, `pytest.ini`, `setup.cfg`, `mypy.ini` at root) — report step F should state this.

## 2. Files Modified/Created So Far for T3–T8

**None.** Zero implementation files changed or created. The only T3–T8-related work completed is inspection + baseline testing. `publisher.py`, `oauth_manager.py`, `client.py`, scheduler, accounts/database.py, callback_server.py are all untouched (tracked-file diff is empty; files are untracked but byte-identical to what was inspected).

## 3. What Is Implemented vs. Remaining

### Done (before this task / prerequisites)
- **T1 (SSL secure by default)** and **T2 (atomic single-use OAuth state)** — complete, committed as `08fd6fe`.
- **Baseline test results recorded (verbatim, this session):**
  - Full suite: `67 failed, 661 passed in 33.35s` (exit 1); re-run `67 failed, 661 passed, 137496 warnings in 37.95s`. Baseline failure list is in section 6 below and matches the recorded baseline exactly.
  - Accounts: `138 passed in 12.70s` (global python) and `138 passed in 16.64s` (`.venv`).
  - The 67 failures are all in `tests/ai_orchestrator/*` (pytest-asyncio async-mode: "coroutine was never awaited" RuntimeWarnings), `tests/integration/test_pipeline.py` (9, TestRenderingPhase + TestApprovalEnforcementSecurity), and `tests/operator/test_operator_cli.py` (3, TestOperatorCLI::test_sources_*). None are in accounts/publishing/scheduler/compliance.
- **Complete code inspection of all T3–T8 targets** (every file below read in full or verbatim sections; defect list verified line-by-line).

### Remaining (all of T3–T8)
1. **T3 — Shared API resilience module** (new leaf package `backend/common/` with `resilience.py`): error classification (auth/authz/rate-limit/temporary-server/network/timeout/invalid/permanent/unknown), `RetryConfig` dataclass (max_attempts, initial_delay, max_delay, multiplier, jitter, retryable codes), retry execution with exponential backoff + random jitter, Retry-After parsing/honoring, rate-limit header capture for **`x-app-usage` AND `x-business-use-case`**, credential-safe structured logging (never log tokens/secrets), auth failures (401/403) classified non-retryable and never as temporary network errors. Integrate into `publisher.py::_make_request` and `oauth_manager.py` call sites. New mocked tests.
2. **T4 — Publisher reliability**: fix `upload_media` builds `files` but doesn't pass them (publisher.py:318-322); fix `dir()` bug at publisher.py:216; no blind retry of non-idempotent POSTs (media_publish must not be re-POSTed on timeout/unknown outcome); reconcile unknown outcomes before re-operating; preserve creation IDs; distinguish confirmed failure vs unknown outcome; escalate to manual review when reconciliation inconclusive. New mocked tests (tests/publishing/test_publisher.py).
3. **T5 — Publishing correctness + duplicate prevention**: `publish_media` never sends `creation_id` (publisher.py:357-365 — use `MediaPublishRequest`/`creation_id` in body); duplicate guards (local DB + atomic execution + existing-publication verification + remote reconciliation); atomic execution in `PublishingClient.process_job` (backend/publishing/client.py); execution-time compliance recheck preserving exact semantics: BLOCKED never publishes, PENDING_APPROVAL never executes, REQUIRE_APPROVAL stays approval-gated, IDENTITY_UNKNOWN stays fail-closed unless policy permits, WARN policy-configurable; `job.compliance_check_id` preserved. Existing `tests/publishing/test_database.py` must stay green.
4. **T6 — Token renewal**: verify against official Meta docs (do not assume refresh_token exists; Instagram Login long-lived tokens refresh via `GET https://graph.instagram.com/refresh_access_token` with the long-lived token as `access_token` — current code omits `grant_type=ig_refresh_token`, which official docs specify; **verify before changing**; do NOT change verb GET); fix `_attempt_token_refresh` (backend/accounts/account_service.py) which requires `account.refresh_token` (always None) → structurally broken; timezone-aware expiry (TokenExpiryChecker currently naive; `tests/accounts/test_oauth_manager.py` TestTokenExpiryChecker computes naive `expected = datetime.now() + timedelta(...)` — normalize naive inputs as UTC or update those directly-related tests with documentation); refresh-before-expiry (buffer), no token loss on failed refresh, explicit reauth-required status; move secrets out of URL query params where API allows (publisher `params['access_token']`, oauth_manager long-lived/debug/refresh/me calls put secrets in query strings); **fix the broken test `test_refresh_token_failure` (tests/accounts/test_oauth_manager.py:457-474 — patches `httpx.Client.post` but code uses GET → currently hits real network); change the TEST to patch `.get`, not the code**.
5. **T7 — Scheduler atomic claiming + recovery**: `backend/scheduler/database.py` — no atomic job claiming (no BEGIN IMMEDIATE/conditional UPDATE), `_active_jobs` is process-local dict only; stale RUNNING recovery with lease timestamps; distinguish safe-to-retry vs uncertain-side-effect jobs (no blind replay); never reset completed jobs; atomic schedule creation (check-then-insert race in `backend/scheduler/engine.py` and client); fix `engine.process_queued_job` bypassing compliance — route through `SchedulerClient.execute_job()` → `submit_job()` → `process_job()` (already correct in client.py). No long-running DB write transactions held open across HTTP waits.
6. **T8 — Callback HTML + encryption hardening**: `backend/accounts/callback_server.py` — escape untrusted `error_message` in `<pre>` (XSS), no reflection of codes/state/tokens, safe headers; `backend/accounts/database.py` — `_get_or_create_key()` silently generates Fernet key (must fail clearly when absent, never silently replace); `get_decrypted_tokens()` returns raw ciphertext on decrypt failure (must raise explicit error taxonomy: invalid key / invalid ciphertext / missing value / corrupted credential / config failure; never return fake credentials or empty strings).
7. **Cross-task checks + full test sequence** (T3→T4→T5→T6→T7→T8→accounts→publishing→scheduler→compliance/integration→complete suite), compare every failure against baseline; **never hide failures or modify unrelated tests**; previously reported failures must be compared to actual baseline.
8. **Final report sections A–H**, then STOP. No Phase 3.

## 4. Current Task and Precise Next Action

**Current task:** T3 — shared resilience module. Zero code written yet.

**Precise next action:** Create `backend/common/__init__.py` + `backend/common/resilience.py` as a **leaf package** (import nothing from `backend.accounts`/`backend.publishing` — both have heavy import-time side effects; `backend/__init__.py` is a trivial docstring, verified safe). Then integrate into `publisher.py::_make_request` and `oauth_manager.py` five httpx call sites, preserving the test contracts in section 5. Then write mocked tests (e.g. `tests/publishing/test_publisher.py` and a resilience test file) and run pytest for the T3 targets.

## 5. Non-Negotiable Test/Behavior Contracts (verified verbatim)

**oauth_manager (tests/accounts/test_oauth_manager.py, 474 lines):**
- `exchange_code` MUST construct `httpx.Client(verify=verify_ssl, timeout=30.0)` — SSL tests patch the class and assert `mock_client_class.call_args[1].get('verify')` is True/False.
- `exchange_code` MUST use `httpx.Client` as context manager + `client.post`.
- `validate_token` MUST call through `httpx.Client` instance methods (test patches `httpx.Client.request`) and **return a dict, never raise**.
- Other tests patch `httpx.Client.get` for validate/failure/refresh/me paths.
- ValueError messages: "Token exchange failed", "Token refresh failed", "Long-lived token exchange failed".
- TokenExpiryChecker test `test_calculate_expires_at` compares against naive `datetime.now() + timedelta(seconds=3600)` within 2s — tz-aware returns will TypeError against naive; normalize naive→UTC or update those tests with documentation.

**publisher (`_make_request`):**
- Uses module-level `httpx.get` / `httpx.post` imported inside the method (`import httpx` inside `_make_request`) — new tests must patch module-level functions; keep this patchable surface.
- `RateLimitInfo`/`RetryConfig` dataclasses defined in publisher.py (lines 31-46) have **zero external dependents** (grep-verified) — safe to restructure/re-export via the shared module.
- Scheduler's `SchedulerRetryConfig` (backend/scheduler/config.py:13) is separate — do not touch.
- Class constants: BASE_URL `https://graph.facebook.com`, APIVersion v27.0/LATEST, URL pattern `get_api_url(self.ig_user_id) + f"/{endpoint}"`.
- `PublishingDatabase.add()` compliance semantics (BLOCKED→ValueError unless override; REQUIRE_APPROVAL→PENDING_APPROVAL; WARN/IDENTITY_UNKNOWN→PENDING_APPROVAL unless policy permits; `job.compliance_check_id` set for all) must be preserved exactly by T5 — `tests/publishing/test_database.py` must stay green.

**Compliance (backend/compliance/database.py):** `should_permit_identity_unknown()` / `should_permit_warn_proceeding()` → `get_policy(key, default=False)` — deny-by-default, code is source of truth.

**Integration:** `backend/integration/` is the E2E pipeline package, NOT the home for the resilience module.

## 6. Baseline Failure List (67, verbatim from recorded baseline)

tests/ai_orchestrator/test_interfaces.py: test_complete_with_provider, test_stream_with_provider, test_complete_success (Anthropic ×2), test_complete_success/error (OpenAI ×2) — 6
tests/ai_orchestrator/test_orchestrator.py: 25 failures (submit/get/cancel/retry/approvals/recover/workflow/scheduled/stale/queries/integration) — full list in task output `b73kstotd.output` (temp) and prior transcript
tests/ai_orchestrator/test_planner.py: 14
tests/ai_orchestrator/test_state_manager.py: 10
tests/integration/test_pipeline.py: 9 (TestRenderingPhase::test_rendering_completes_approved_workflow; TestApprovalEnforcementSecurity ×8: test_unauthorized_approver_rejected, test_missing_approver_identity_rejected, test_approval_denial_stops_workflow, test_expired_approval_rejected, test_duplicate_approval_rejected, test_timeout_blocks_rendering, test_direct_state_manipulation_cannot_bypass, test_rendering_requires_valid_approval_record)
tests/operator/test_operator_cli.py: 3 (test_sources_list, test_sources_by_uuid, test_sources_by_platform)

All 67 are in ai_orchestrator (pytest-asyncio async-mode) / integration / operator. **Any failure outside this set after T3–T8 changes = regression introduced by this work.**

## 7. Verified Defect List for T3–T8 (with file:line)

1. `publish_media()` never sends `creation_id` — publisher.py:357-365 (T5)
2. `_make_request` blindly retries POSTs on timeout/ConnectError — publisher.py:206-223 (T4)
3. No jitter, no Retry-After honoring; only `x-app-usage` parsed — publisher.py:189-196, 227-239 (T3)
4. No atomic claim / no execution-time compliance recheck in client.process_job — backend/publishing/client.py:127-193 (T5/T7)
5. Secrets in URL query params: publisher `params['access_token']` (138), oauth_manager long-lived (163-168), debug_token w/ app_secret (198-205), refresh (237-242), /me (271-277, 300-306) (T6)
6. Naive datetimes: TokenExpiryChecker (oauth_manager.py:317-357), callback_server expires_in, accounts `_row_to_model`, publishing models mark_* (T6/T8)
7. `refresh_token()` GET omits `grant_type=ig_refresh_token` — oauth_manager.py:223-255 — verify against official docs (T6)
8. `_attempt_token_refresh` requires `account.refresh_token` (always None) → structurally broken — backend/accounts/account_service.py (T6)
9. Plain sqlite connections, no busy_timeout/WAL in publishing, scheduler, AND accounts DBs (T7)
10. Compliance statuses only enforced in PublishingDatabase.add() (preserve; checker never emits statuses itself) (T5)
11. Scheduler engine: no atomic claim, `_active_jobs` process-local, no stale-RUNNING leases/recovery, check-then-insert race (engine AND client), `process_queued_job` compliance bypass, naive datetimes, no safe-to-retry vs uncertain-side-effect distinction (T7)
12. Callback HTML XSS: unescaped `error_message` in `<pre>`; no security headers (T8)
13. `_get_or_create_key()` silent key generation — backend/accounts/database.py (T8)
14. `get_decrypted_tokens()` silent raw-ciphertext return on decrypt failure — backend/accounts/database.py (T8)
15. No Fernet key format validation (T8)
16. `upload_media` builds `files` but doesn't pass to `_make_request` — publisher.py:305-322 (T4)
17. Timeout handler `dir()` bug — publisher.py:216 (T4)
18. No lint/type-check config exists (report step F)

## 8. Test Commands (PowerShell; no `&&` in PS 5.1)

```powershell
# Full suite (baseline: 67 failed, 661 passed)
.\.venv\Scripts\python.exe -m pytest tests\ -v --tb=no -q
# Accounts (baseline: 138 passed)
.\.venv\Scripts\python.exe -m pytest tests\accounts -v
# Publishing (baseline: all passing: test_database.py, test_models.py)
.\.venv\Scripts\python.exe -m pytest tests\publishing -v
# Scheduler / compliance / integration as needed
```

**Rule:** every failure must be compared against section 6's baseline list; anything new is a regression to fix; ai_orchestrator/integration/operator failures matching baseline are pre-existing and must not be "fixed" by touching unrelated tests.

## 9. Blockers / Notes

- **Compaction failures** (the reason for this handoff). No work lost: zero code changes existed to lose.
- python:* commands require explicit approval (CLAUDE.md security note) — expect prompts when running pytest.
- Today: 2026-12-05. Windows PowerShell 5.1 (no `&&`, no ternary; use `;` / `if ($?)`).
- One account exists: @kan.ki_7 (real Creator account). All testing mocked. **Security restrictions (spec §11) remain in force:** no live publishing/OAuth/token refresh/SSL weakening/approval bypass; no invented credentials or responses; never log secrets; use mocks + local fixtures only.
- Single-file context issue: `backend/accounts/__init__.py` has import-time side effects (`_default_service = AccountService()`); `backend/common` must be a leaf.

## 10. Next Steps (for the fresh conversation)

1. Read this handoff, then read `backend/publishing/publisher.py` (full), `backend/accounts/oauth_manager.py` (full), `backend/publishing/client.py`, `backend/accounts/account_service.py`, `backend/scheduler/` (database, engine, client, config, models), `backend/accounts/database.py`, `backend/accounts/callback_server.py`, and the existing tests that constrain changes (tests/accounts/test_oauth_manager.py, tests/publishing/*).
2. Implement T3 first (new `backend/common/` leaf package + integration + mocked tests), run targeted tests.
3. Proceed T4→T5→T6→T7→T8 in order, targeted tests after each, then full sequence, comparing all failures to baseline.
4. Produce final report A–H. Stop. No Phase 3.
