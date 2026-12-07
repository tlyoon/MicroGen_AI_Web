# Root-cause: Yoga6 universal session bootstrap fatal PR inventory race

**7 December 2026.**

## Witnessed failure

At 10:34 MYT, after the source-reviewed PR #753 had merged into protected GitHub main and a G2 technical Codex worker had legitimately completed, the V12 controller logged `UNIVERSAL_SESSION_BOOTSTRAP_HELD ... PR_INVENTORY_RACED`. The exact failing source was `selenium_pipeline.development_session_bootstrap_v2.main`, line `require(len(prs)==record["unresolved_pr_count"])`.

The first list of live GitHub open PRs was obtained during `snapshot`. A second list was obtained later during the optional `--apply-pr-refresh` phase. Legitimate concurrent creation, merge or source-only PR update can occur between these reads, especially when Codex workers and independent repair PRs are active. Treating **count disagreement** as a fatal development-stage failure caused the entire controller to stop, despite no underlying source invalidity. Conversely, the same count with a different PR head or replaced PR number would have passed this insufficient count-only protection.

## Reviewed architectural repair

- Reconcile exact `(PR number, head SHA)` identities and current protected GitHub main between the initial immutable handoff and the final proposed refresh.
- On any addition, closure, changed head, different same-sized PR set or main advancement, record `PR_INVENTORY_ADVANCED_RECHECK_NEXT_CYCLE` with exact differing numbers. If GitHub's per-PR detail differs from its own earlier list page in the same enumeration, return `PR_INVENTORY_CHANGED_DURING_DISCOVERY_NO_REMOTE_WRITE` instead of a fatal hold. **No GitHub branch writes, no new model Send, and no replay** are permitted from a stale snapshot.
- The controller continues rather than raising the old fatal `PR_INVENTORY_RACED`. The next scheduled cycle fetches a fresh authoritative snapshot and can act only after both views agree.
- Invalid SHA, duplicate PR, unbounded PR inventory, missing source contract, unsafe owner or uncertain prior remote update remain fail-closed. Existing atomically persisted `pr_refresh_<number>_<head>.json` still prevents duplicate branch-update calls.
- Append one reusable recovery-registry mechanism and synchronize all eight downstream native SHA dependencies.

## Regression evidence

Windows tests exercise a new PR, a closed PR, a revised head, a different PR with the same count, changed protected main, malformed/duplicate identities, a no-write bootstrap main invocation under a race, and a stable authorized exact-head refresh with single-use claim and no replay. Existing universal five-gates tests remain enabled.

This closes a **concurrency failure** in the cross-session PR refresh, not the broader problem of creating arbitrary new safe engineering requirements when no independently verified backlog exists. It also does not grant academic G2/G3 acceptance or publication.
