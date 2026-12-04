# MicroGen_AI_Web — restart any code-development ChatGPT/Codex session

This is a portable handoff mechanism. A newly opened plain ChatGPT Chrome
conversation is **not guaranteed** to read local AGENTS.md automatically.
Paste the bootstrap prompt below or use a connected Space/Project workflow
that reads the current repository first.

## Bootstrap command on any authorized Windows development PC

Run from a verified current-main MicroGen_AI_Web checkout:

    python -m selenium_pipeline.development_session_bootstrap_v2 --repo . --check

For a durable local receipt:

    python -m selenium_pipeline.development_session_bootstrap_v2 --repo . --check --state-dir <approved_existing_journal_folder>

Do not invent a shared state-dir path or assume Google Drive is an atomic
cross-PC lock; unique task ownership requires a GitHub create-ref/readback.

## Paste into a new ChatGPT Chrome chat

Continue MicroGen_AI_Web as a source-grounded, long-horizon code-development
session. First fetch the latest protected GitHub main and AGENTS.md. Read
the v7.1 contract and all tracked amendments. Run the read-only session
bootstrap to enumerate open PRs and the original machine-specific unfinished
task receipts. Reconcile main/PR/CI source identities; do not repeat any
uncertain model or GitHub operation. Preserve previous original source,
historical blocker outcomes and source hashes. For blocker repairs, implement
the reusable recovery handler and regression/fault injection, and register
it in recovery_registry_v1.json. Complete exact-head Windows CI,
protected merge, guarded PC refresh, and a DISTINCT GitHub-claimed next
worker task before counting progress. Never infer a worker start from a
heartbeat or claim that a local policy is the latest without live GitHub
comparison. Maintain all existing provider-cost and academic QA requirements.

## Caveats and required evidence

The bootstrap produces a verifiable snapshot, not an implicit ChatGPT
tool invocation. PC task scheduler and Chrome sessions require a compatible
installation and access to GitHub; a stale installed controller must be
guardedly updated before it can enforce amended policies. Offline, uncertain
writes, missing user authorization or failed Windows CI remain explicit
HELD conditions.

## Shared cross-PC startup cards

The native Yoga 6 controller also writes immutable JSON handoffs and
readable START_NEW_CHATGPT_SESSION_*.md files in the shared Drive folder
G:\My Drive\Projects\working_codes\MicroGen_AI_Web_Development_Handoff_v2.
These are historical evidence, not authoritative distributed locks. A new
Chrome session must still reconcile the latest GitHub main, PR statuses and
owner receipts before any write; claims use atomic GitHub references.
