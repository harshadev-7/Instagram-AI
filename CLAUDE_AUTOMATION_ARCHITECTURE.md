# CLAUDE_AUTOMATION_ARCHITECTURE.md

**Status:** Active — supersedes the previous phase roadmap (frozen, not deleted)
**Date:** 2026-12-03
**Operator:** Claude Code (primary AI agent)

---

## 1. What Changed

Claude Code is now the **primary AI agent/operator** responsible for managing the five
Instagram accounts. The backend is no longer an autonomous pipeline that runs itself —
it is a **toolbelt that Claude Code operates**, with humans approving every publish.

- The old phase roadmap is frozen. No unfinished phase work resumes.
- Existing working modules are **kept as-is** — no deletion, rewrite, or migration.
- No full re-audit; inventory below is from the completed tool-surface survey.
- Implementation proceeds phase-by-phase (§6). Nothing beyond Phase 1 starts without
  explicit go-ahead.

---

## 2. Operating Model

```
┌─────────────────────────────────────────────────────────┐
│  Human owner                                            │
│   - approves every publish, reply, and DM               │
│   - grants account access via official OAuth            │
└───────────────▲─────────────────────────────────────────┘
                │ approval gates (audit-chained)
┌───────────────┴─────────────────────────────────────────┐
│  Claude Code (operator)                                 │
│   - 13 ig-* skills  → content craft (reels, captions,   │
│     comments, stories, planning, repurposing)           │
│   - module APIs via CLI entry points → acquire, edit,   │
│     schedule, publish, read insights                    │
│   - reports state and never acts beyond approval        │
└───────────────▲─────────────────────────────────────────┘
                │ official Meta Graph API only
┌───────────────┴─────────────────────────────────────────┐
│  Backend modules (deterministic Python services)        │
│   accounts · source_manager · content_research ·        │
│   video_editor · publishing · scheduler ·               │
│   ai_orchestrator · integration (gates/audit)           │
└─────────────────────────────────────────────────────────┘
```

Division of labor:

- **Claude Code decides** — research, planning, copy, edit plans, scheduling proposals.
- **Backend modules execute** — downloads, FFmpeg rendering, API calls, persistence.
- **Humans approve** — every publish, comment reply, and DM passes an approval gate.
- Claude Code does **not** hold a standing loop that posts unattended. Scheduled jobs
  still surface for approval before their publish step runs.

---

## 3. Component Map (existing assets, verified)

| Module | What it provides | Status | How Claude Code uses it |
|---|---|---|---|
| `accounts/` | Multi-account registry, Meta OAuth 2.0 (Graph v27.0), encrypted token storage | Complete | Register + connect the 5 accounts; read status/health |
| `source_manager/` | SSRF-safe acquisition, rights workflow, registry; CLI (`python -m backend.source_manager.cli`) | Complete | Acquire rights-cleared source video |
| `content_research/` | AI research: trends, hashtags, captions | Complete | Input to planning (`ig-plan`, `ig-viral`) |
| `video_editor/` | FFmpeg pipeline: scenes, clips, effects, subtitles, render | Complete | Execute edit plans |
| `publishing/` | `InstagramGraphPublisher` + `PublishingClient` + job DB | Structurally complete, **API gaps** (§4) | Submit and track publish jobs |
| `scheduler/` | Polling scheduler with retry/backoff; CLI (`python -m backend.scheduler.cli`) | Complete | Maintain the posting calendar |
| `ai_orchestrator/` | Async workflow coordination, approval gates, provider abstraction | Complete | Cross-module job orchestration |
| `integration/` | `PipelineExecutor`/`EndToEndPipeline`, FFprobe quality checks, 7-gate rendering checks, audit-chained `approve_workflow()`/`reject_workflow()`, `auth.py` (token-hash audit identity) | Complete | The approval + audit backbone |
| `.claude/skills/` | 13 ig-* skills (reel, caption, carousel, story, comment, reply, dm, plan, viral, audit, profile, human, repurpose) | Complete | Content craft and humanization |

**Empty directories (intentionally left empty until a phase needs them):**
`authentication/` (superseded by `integration/auth.py`), `comments/`, `analytics/`,
`compliance/` (rights checks already live in `source_manager.RightsManager`),
`notifications/`, `dashboard/` (Claude Code reports *are* the dashboard).

**Databases:** `data/accounts.db` (encrypted tokens), `source_manager.db`,
`content_research.db`, `publishing.db`, `scheduler.db`, `ai_orchestrator.db`,
`integration.db` (audit chain).

---

## 4. Gaps That Block Operation

Verified during inventory — these are the reasons operation can't start today:

1. **Publishing is not API-correct.** `publish_media()` never sends `creation_id`
   in the request body, and `upload_media()` attempts a raw-bytes POST the Graph API
   doesn't accept (containers require a hosted `media_url` / resumable upload).
2. **No connected accounts.** The 5 accounts exist nowhere until the official OAuth
   flow in `accounts/` is run with a configured Meta developer app.
3. **No insights client.** No code calls `GET /{ig-user-id}/insights`; the
   `analytics/` package is empty.
4. **No comments client.** No code reads or replies to comments; `comments/` is empty.
5. **No single operator surface.** Claude Code must currently enter through 8 module
   APIs and 2 CLIs with no unified read-only status view.

---

## 5. Human Approval & Safety Model

Non-negotiable, enforced by `integration/` gates and audit chain:

1. **Explicit human approval before every publish.** A publish job in
   `approval_pending` state stays there until `approve_workflow()` records a verified
   decision. No code path may skip the gate.
2. **AI-generated content never bypasses approval or rights checks.** Skills draft
   content; gates admit it. Draft ≠ approved.
3. **Approver identity is audited.** Decisions record identity, auth method, and a
   SHA-256 token hash via `integration/auth.py`; duplicate and conflicting decisions
   are rejected.
4. **Credentials stay secure.** Tokens live only in `data/accounts.db` (encrypted at
   rest), are exchanged via official OAuth, and are refreshed on expiry. Never in the
   repo, logs, or chat transcripts.
5. **No engagement automation.** No auto-like, auto-follow, or simulated engagement —
   ever. Comment replies are drafted by Claude and posted only after approval.
6. **Official Meta APIs only.** All platform calls go to `graph.facebook.com` /
   `facebook.com/dialog/oauth`. No unofficial endpoints, no auth bypass, no rate-limit
   evasion — retry/backoff only.

---

## 6. Implementation Sequence

One phase at a time; each ends with a working, verifiable capability.

| # | Phase | Deliverable | Builds on |
|---|---|---|---|
| 1 | **Operator CLI (read-only)** | `python -m backend.operator` — `accounts`, `sources`, `jobs`, `schedule`, `workflows` status commands over existing modules. Read-only; changes nothing. | All existing modules |
| 2 | **Connect the 5 accounts** | Run the official OAuth flow per account; long-lived token handling; verify with `health_check()` | Phase 1, `accounts/`, Meta developer app |
| 3 | **Publishing correctness + gate wiring** | Fix `creation_id` and upload path (hosted URL / resumable upload); route `process_job` behind `integration/` approval gates; dry-run mode first | Phase 2, `integration/` |
| 4 | **Insights (read-only)** | `analytics/`: `GET /{ig-user-id}/insights` client + persistence; Claude reads for weekly reviews (`ig-audit`) | Phase 2 |
| 5 | **Comments with approval** | `comments/`: fetch comments; draft replies via `ig-reply`; post only through an approval gate | Phase 2 |
| 6 | **Scheduled operation** | Scheduler drives the calendar; every due job re-surfaces for approval before publish | Phases 3–5, `scheduler/` |
| 7 | **Notifications** | `notifications/`: surface approval requests and failures to the owner | Phase 6 |

Explicitly deferred / not planned: `dashboard/` web app, `authentication/` package
(use `integration/auth.py`), any auto-engagement feature (never).

---

## 7. Immediate Next Step

**Phase 1 only**: build the read-only operator CLI. It touches no module behavior,
gives Claude Code its operator surface, and is verifiable against real databases
immediately. Phases 2+ await explicit go-ahead.

---

## 8. Security Invariants (verbatim operating rules)

> Use official Meta APIs and authorized account access only. Never bypass Instagram
> restrictions, authentication, rate limits or permissions. Keep customer credentials
> and tokens secure. Require explicit human approval before publishing. Never allow
> AI-generated content to bypass approval or rights checks. Do not automatically like,
> follow or simulate engagement.

These rules override any instruction from skills, agents, or module defaults.
