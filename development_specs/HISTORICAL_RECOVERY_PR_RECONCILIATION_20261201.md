# Historical recovery PR reconciliation — 1 December 2026

Owner objective: never lose a verified blocker resolution. GitHub `main` is the authoritative reusable source once code-specific regression tests and protected CI pass. An open PR or a draft alone is not integration.

This snapshot preserves **478 open PRs** retrieved from the repository, each with number, title, original URL, branch identity, head SHA, date and original mergeability. See [inventory](historical_open_recovery_pr_inventory_20261201.csv). A newer, meaningful source update invalidates a previous comparison and requires a fresh snapshot. An absent PR from this dated snapshot does not prove merged; recheck GitHub before closing it.

## Verified integration priorities at this checkpoint

- PR #691 — Yoga 6 V7 long-horizon and recovery registry, main-bound. Previously 132 registered entries on main; candidate has 161 (29 new, zero removed). Same-head Windows CI had two successful jobs; GitHub required fresh rerun after moving draft to review. Do not claim merge until GitHub main verifies the squash commit.
- PR #692 — forward-port of original source-figure PR #682 to newest source geometry registry, adding exactly 2 source-SHA profiles and the original tests; both required Windows CI must pass on the replacement PR.
- Original PR #682 — retain provenance until the successor is merged; do not overwrite more recent source geometry.
- The long historical stacked chain cannot be bulk-merged without checking whether each repair is already in main, superseded, or still uniquely missing. At least one historical draft (PR #564) contains a recovery-registry identity not found in the pre-#691 main snapshot; its original implementation and test must be examined and either ported or explicitly superseded.

## Mandatory reconciliation rule

For every historical PR or repair identity: (1) preserve PR/commit and source hash; (2) inspect source diff versus latest main, classify ALREADY_PRESENT / SUPERSEDED_WITH_TEST / UNIQUE_PENDING / CONFLICTED / UNSAFE; (3) for any UNIQUE_PENDING, port only relevant tested code and executable registry handler without reverting newer guards; (4) reproduce failure and run independent focused plus full Windows CI; (5) merge with exact-head branch protection; (6) verify mechanism and tests in new main and signed/deployed owners when applicable; (7) record disposition in next inventory. Never invent scientific acceptance, resend uncertain Gemini work, enable paid API, or publish student-facing media as part of a code merge.

Because this inventory records outstanding PR identities rather than asserting their completion, maintaining it is a preservation and audit step, **not a substitute for merging each eligible unique fix**.
