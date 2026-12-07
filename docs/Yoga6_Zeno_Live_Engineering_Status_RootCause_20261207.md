# Architectural fix: historical Yoga 6 owner run misclassified as current code-development stall

**Reviewed on 7 December 2026.**

## Historical failure

The original immutable Yoga6 owner JSON `automatic_continuation_v1.json` recorded run-13 transport failure and `last.state=HELD`. It is intentionally never rewritten. Even after protected PRs #744, #749, #751, #752 and #753 landed on GitHub main, `development_zeno_governor_v1.owner_observation` used that old owner record alone to label all subsequent runs `ARCHITECTURAL_ROOT_CAUSE_ESCALATION`. `actual_owner_launches` remained 13 and `nonprogress_cycles` exceeded 780. The newer Codex selector's actual task, approval, source-only scientific test, PR promotion, and integration checkpoints are in `reviewed_next_task_v1/reviewed_codex_dispatch_v1.sqlite3`. They were not consulted by Zeno.

This is a **source-of-truth conflict**, not a generic need for more retries or a fixed session counter. It is also distinct from academic G2/G3 scientific acceptance, which remains explicitly unverified.

## Reviewed repair

- Read the latest current-main Codex dispatch checkpoint using a read-only, size-bounded SQLite transaction. Verify checkpoint SHA-256, source main identity, safe status, no student publication, and `academic_progress=false`. For an `INTEGRATED` checkpoint independently verify its task row and source target exist in the currently protected Git tree.
- On genuine integrated task, report `engineering_progress_verified=true` **once per distinct SHA-backed receipt**, not for every scheduled polling cycle. Leave the legacy immutable owner ledger and all independently verified academic high-water counters unchanged.
- Distinguish `REVIEWED_ENGINEERING_SCOPE_COMPLETE` from an operational failure. A source-only complete scope must never authorize invented new author tasks; G2/G3 scientific acceptance remains pending.
- Recognize `REVIEWED_CODE_TASK_IN_PROGRESS` for current model/PR handoff and use the current hold as the relevant blocker. On a newly merged protected main where the newest journal checkpoint is still bound to the previous commit, report `WAIT_CURRENT_MAIN_DISPATCH_CHECKPOINT` initially, then escalate only if no current checkpoint appears after a bounded number of cycles. Do not falsely label the old run-13 transport hold as current.
- Append a permanent reviewed recovery-registry rule and update the eight native SHA dependencies through `Refresh-MicroGenRegistryIntegrityPins.py`. Preserve protected CI, native guarded deployment, evidence no-replay, and all paid-provider restrictions.

## Independent verification

The Windows regression suite covers immutable historical-owner and live-new-source integration in real local Git repositories; hash tampering, old commit replay, academic/publication spoofing, exactly-once engineering receipts, current source-scoped completion, and missing current-main checkpoint with bounded escalation. The normal Zeno tests for genuine historical holds remain enforced.

This fix corrects **accurate stage classification and recovery**. It does not claim unlimited autonomous new source creation beyond independently reviewed requirements, scientific acceptance, or student publication. Long-horizon progress must still be observed through protected PRs, verified native refresh, and autonomous next-task selection.
