# Yoga 6 Git checkout EOL pin conflict — cross-session root-cause repair (2026-12-06)

## History reviewed

- PR #663 (`5999943`) already added `_equal_except_crlf` to `development_verified_candidate_promotion_v1.py`, but that path is for candidate promotion, not the Yoga 6 Codex task selector.
- The December 6 session after PR #738 reported a `CODEX_PINNED_FILE_BYTES_CHANGED` stall on six CRLF-converted files; manually restoring the exact Git blobs unblocked the run, but did not change the selector.
- PR #749 (`da59a154871fcee812d4c581d4bf45cc013b3779`) expanded independently reviewed G2/G3 task discovery and merged with both Windows CI jobs passed. The native controller was installed; new G2 source/test files were still present as CRLF despite Git reporting a clean checkout. The selector again held with `CODEX_PINNED_FILE_BYTES_CHANGED`. A manual two-file restoration allowed one later dispatch.

## Root cause

The Git index and the controller enforce different notions of identity. Git may report an older Windows checkout clean (index cache, checkout conversion and later `.gitattributes` updates) while the raw worktree contains CRLF and the approved Git source blob contains LF. A prior solution fixes the promotion path, but the task selector continued to compare raw bytes with the canonical blob on every run. Updating GitHub main and reinstalling native hashes does not retroactively normalize every worktree file.

## Repair scope

The selector's `pinned_blob` always retrieves and returns the exact approved Git blob, preserving all source/test SHA pins. An exception is made **only** when local bytes differ exclusively by LF-to-CRLF conversion, with no stray CR or BOM, while the local checkout is clean and HEAD equals the exact approved main. The selector does not rewrite or stage the worktree and does not alter GitHub, the claim ledger, provider budget, or native packages.

Any ordinary source change, mixed line endings, dirty checkout, wrong HEAD, missing blob, or unsafe file continues to fail closed with the original pinned-file error.

This prevents the recurring false block within the reviewed selector while retaining integrity. The two affected G2 source/test paths now explicitly use `.gitattributes` `text eol=lf` for future checkouts; this complements the read-only compatibility rule for historical checkouts. Other source-byte preservation rules are unchanged. The selector remains deliberately fail-closed if Git itself identifies the checkout as dirty; that case requires a separately guarded worktree reconciliation, not silent acceptance.

## Validation and deployment requirements

The new Windows fault-injection test uses a real local Git repository for source identity and negative cases. It also simulates the historically observed case where Git reports a clean checkout with differing raw CRLF bytes. The test proves no local file mutation and rejects modified source, BOM, mixed line endings, dirty checkout, and incorrect HEAD. Existing Yoga 6 selector/admission and protected Windows CI must pass before protected merge.

The first protected Windows CI check exposed a second, historically recurring conflict: an appended registry entry changes the integrator's SHA dependency graph. This was resolved using the repository's existing `scripts/Refresh-MicroGenRegistryIntegrityPins.py --repair-existing-pins` after the initial commit. The script verified all eight dependent edges; no integrity check was bypassed. Future registry appends must run the same supported pin synchronizer before CI.

Changes are isolated from the running owner task and scheduled controller. Merge and native deployment must use the already established protected PR and SHA-pinned guard path. No student publication or paid fallback is authorized. Mark permanent recovery as **verified only after** GitHub CI, merge, guarded source refresh, and at least two successful subsequent unattended task cycles.
