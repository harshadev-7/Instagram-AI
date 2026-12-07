# Phase 5: Comments & Engagement Module

## Overview

Phase 5 upgrades the Comments module from a basic classification/reply scaffold into a full engagement engine: multi-dimensional AI classification, brand-toned reply generation, a hash-bound human approval center, paginated SQLite persistence with dedup, multi-account support, and NotificationService wiring for all four comment notification types.

All send/publish paths remain **mock/stub only** behind human approval (Phase 9 exclusion respected — no live Instagram writes).

## Architecture

### Module Structure

```
backend/comments/
├── __init__.py            # Package exports
├── models.py              # Pydantic models + Phase 5 enums
├── config.py              # CommentConfig, BucketPreferences, ReplyConfig, ApprovalConfig
├── ingestion.py           # Graph API comment ingestion (mock client), pagination, dedup, multi-account
├── classifier.py          # Bucket triage + sentiment/toxicity/spam/topic + AI fallback
├── replier.py             # Reply generation with brand tone + escalation/moderation rules
├── approval_center.py     # Human approval workflow with content-hash binding
├── storage.py             # SQLite persistence: pagination, filtering, dedup, multi-account
├── service.py             # CommentService orchestrator + NotificationService wiring
└── logging_config.py      # Module logging
```

### Data Models (`models.py`)

New Phase 5 enums:

```python
class SentimentType(str, Enum):
    POSITIVE = "positive"; NEUTRAL = "neutral"; NEGATIVE = "negative"; MIXED = "mixed"

class ToxicityLevel(str, Enum):
    NONE = "none"; LOW = "low"; MEDIUM = "medium"; HIGH = "high"; CRITICAL = "critical"

class SpamType(str, Enum):
    NONE = "none"; PROMOTIONAL = "promotional"; BAIT = "bait"; SCAM = "scam"; DUPLICATE = "duplicate"

class TopicType(str, Enum):
    QUESTION = "question"; FEEDBACK = "feedback"; PRAISE = "praise"; COMPLAINT = "complaint"
    REQUEST = "request"; SOLICITATION = "solicitation"; OTHER = "other"

class ReplyStrategy(str, Enum):
    DIRECT_ANSWER = "direct_answer"   # Answer the question directly
    ACKNOWLEDGE = "acknowledge"       # Acknowledge substance/feedback
    THANK_ONLY = "thank_only"         # Support/praise: thank, no substance
    ESCALATE_HUMAN = "escalate_human" # Negative/complaint: human must handle
    DEFLECT = "deflect"               # Deflect solicitation/spam politely
    DO_NOT_REPLY = "do_not_reply"     # Toxic or noise: never reply
```

Key models:

- **`Comment`** — full Graph API comment with `account_id` (multi-account), engagement metrics, processing state, reply tracking, moderation flags.
- **`CommentClassification`** — bucket + confidence plus multi-dimensional fields (`sentiment`, `toxicity`, `spam_type`, `topic`, `reply_strategy`) each with its own clamped confidence; `ai_fallback_used` / `ai_provider` track AI-provider usage.
- **`CommentReply`** — reply lifecycle model: `DRAFTED → (approval) → APPROVED → SENT | FAILED | HELD`, with `content_hash` sha256 binding and `graph_message_id` from the mock send path.
- **`ApprovalRequest`** — bound to exact `account_id` + `media_id` + `comment_id` + `reply_draft` via sha256 `content_hash`; `compute_content_hash()` / `ensure_content_hash()` / `verify_content_hash()`; reviewer assignment stored as a Pydantic `PrivateAttr`.
- **`CommentProcessingResult`** — validates `bucket_counts` sum equals `total_processed`.
- **`CommentFilter`** — time range, keywords, engagement, users, buckets for ingestion filtering.

## Classification Pipeline (`classifier.py`)

1. **Bucket triage** (existing, retained): scored heuristics for KEYWORD / LEAD / SUBSTANCE / QUESTION / SUPPORT / NOISE.
2. **Multi-dimensional analysis** (new): sentiment, toxicity, spam type, topic — each with confidence clamped to [0, 1] by Pydantic validators.
3. **Strategy selection**: toxic (HIGH/CRITICAL) → `DO_NOT_REPLY`; complaints/negative → `ESCALATE_HUMAN`; solicitation → `DEFLECT`; questions → `DIRECT_ANSWER`; support → `THANK_ONLY`; substance/lead → `ACKNOWLEDGE`.
4. **AI fallback**: when heuristics are inconclusive, falls back to the AI orchestrator's `MockAIProvider` and records `ai_fallback_used` + `ai_provider`.

## Reply Generation (`replier.py`)

- Per-bucket template generation with brand tone from config.
- **Moderation rules**: toxic comments are never replied to; negative sentiment escalates to human.
- **Approval gate**: low-confidence drafts (`confidence < 0.5`) require approval; keyword-bucket replies are configurable for auto-approval.
- Length validation (short/medium/long categories).

## Approval Center (`approval_center.py`)

Human approval workflow for generated replies.

- **Content-hash binding**: every request binds approval to the exact payload (`account_id|media_id|comment_id|reply_draft`, sha256). If the payload changes after request creation, `approve()` detects the hash mismatch, moves the request to `EDITED` status, and returns `None` — forcing re-approval of the new payload.
- **Deadlines**: urgent → +2h, high → +12h, else `config.approval_deadline_hours`. Overdue requests (≥48h past deadline) auto-reject.
- **Reviewer rotation**: reviewers are assigned round-robin via `set_reviewer_assignment()` (stored in a `PrivateAttr`, not an undeclared attribute).
- **Edit / defer / bulk review**: approvers can edit reply text (moves to `_edited_requests`), defer with `deferred_until`, and process requests in bulk.
- **Response-time tracking**: `approve()` normalizes naive `requested_at` timestamps to the center's timezone before computing elapsed hours (fixes naive/aware subtraction on Python 3.14).
- **Stats**: approval/rejection/escalation counters plus average response time.

## Storage (`storage.py`)

SQLite persistence with Phase 5 additions:

- **Pagination**: `get_pending()` returns the contract dict:
  ```python
  {"items": [...], "total": int, "page": int, "page_size": int,
   "total_pages": int, "has_next": bool, "has_prev": bool}
  ```
- **Filtering**: `CommentFilter` support in list queries (status, bucket, account, time range).
- **Dedup**: unique index on `(graph_comment_id, account_id)` — re-ingesting the same comment updates instead of duplicating.
- **Multi-account**: every table carries `account_id`; queries accept account scoping.
- **close()**: explicit connection close (required on Windows to release temp DB file locks).

## NotificationService Wiring (`service.py`)

`CommentService` uses `NotificationService.get_instance()` (guarded by `NOTIFICATIONS_AVAILABLE` try/ImportError):

| Hook | Notification | Recipient |
|------|-------------|-----------|
| Comment ingested | `send_comment_received` | `account_{account_id}` |
| Approved reply sent | `send_comment_reply_sent` | `account_{account_id}` |
| Toxicity/spam flag | `send_comment_flagged` | `moderation_team` |
| Approval request created | `send_approval_center` | assigned approver(s) |

All notification calls are wrapped in try/except so notification failures never break comment processing.

## Processing Flow

```
ingest (Graph API mock, paginated, deduped, per-account)
  → filter (CommentFilter)
  → classify (bucket + sentiment/toxicity/spam/topic + AI fallback)
  → notify comment_received
  → generate reply (brand tone; toxic → never reply)
  → notify comment_flagged (if HIGH/CRITICAL toxicity or spam)
  → requires_approval?
       yes → approval_center.create_request (hash-bound)
             → notify approval_center
       no  → auto-approve
  → persist (comment, classification, reply draft)
  → on approve → mark sent (mock) → notify comment_reply_sent
```

## Configuration

```python
CommentConfig(
    sqlite_path="data/comments.db",
    timezone="UTC",
    approval_deadline_hours=24,   # normal/low priority deadline
    process_interval_minutes=15,
    auto_process_new=False,
)
```

## Tests

`tests/comments/test_comments.py` — 25 tests, all passing:

```
TestCommentModels (5)            TestCommentReplier (2)
TestCommentConfig (3)            TestApprovalCenter (3)
TestCommentClassifier (5)        TestCommentStorage (3)
TestCommentProcessingResult (2)  TestCommentFilter (1)
TestIntegration (1)
```

Covers: model validation (empty text/username, confidence clamping, enum values), config defaults, bucket classification (keyword/question/support/spam), reply generation and low-confidence approval gating, approval request creation/approval/pending pagination contract, storage round-trip/status queries/statistics, bucket-count validation, filter behavior, and the full ingest→classify→reply→approve→send workflow.

### Test fixes applied (2026-12-06)

1. **`approval_center.py`** — `approve()` normalizes naive `requested_at` to the center's timezone before computing response time (`TypeError: can't subtract offset-naive and offset-aware datetimes`).
2. **`service.py`** — `get_pending_approvals()` unwraps `get_pending()["items"]`; `get_service_stats()` uses `get_pending()["total"]` (Phase 5 pagination dict contract).
3. **`tests/comments/test_comments.py`** — storage fixture closes the connection after yield (fixes `PermissionError [WinError 32]` on Windows temp-dir teardown); `test_get_pending_requests` updated to assert the pagination contract.

## Security & Compliance

- **No live Instagram writes** — the send path is a mock that records `graph_message_id = "reply_{uuid}"`; real publishing stays behind the Phase 8 approval gates and Phase 9 scope.
- **No assumed authorization** — comment ingestion only processes media the account owns/operates.
- **Rights-first** — flagged (toxic/spam) comments are held for moderation, never auto-replied.
- **Approval binding** — approvals are invalidated automatically when the underlying reply payload changes.

## Known Latent Items (non-blocking)

- `approval_center.py` sort fallbacks (`required_by or datetime.max`, `updated_at or datetime.min`) mix naive/aware datetimes if lists contain mixed values — safe with current homogeneous data.
- `deferred_until` comparisons assume aware datetimes from callers.
- `edit_request` sets `updated_at` outside declared fields (works via `validate_assignment=True`, but should be a declared field).
- `notifications/models.py` uses deprecated Pydantic v1-style `class Config` (deprecation warning; migrate to `ConfigDict` before Pydantic v3).

## Status

**COMPLETE** — 25/25 tests passing (2026-12-06).
