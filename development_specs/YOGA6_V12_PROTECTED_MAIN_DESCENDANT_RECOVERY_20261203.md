# Yoga 6 V12 recovery after GitHub protected main advanced

## Failure reproduced and verified

On 3 December 2026, PR #708 merged into protected `main` at `4ba8d70c19013ac42cbc691db043c8744ced7279` after exact-head full Windows CI passed. Three later protected merges (#709, #710 and #711) advanced `main` to `10f8658633a6255912db68dea2a85a94931b3dbe` before Yoga 6's post-merge reconciliation. The one-time finalizer erroneously required current `main` to equal the original PR #708 merge commit, causing repeated `PROTECTED_MAIN_MOVED_AFTER_PR_MERGE` holds even though the PR #708 changes remained in the branch history.

The V12 original successor contained four uncommitted, independently tested files. Original V12 offline QA: **219 passed, 86 skipped**. PR #708 initially failed full Windows CI due to newline normalization of a hash-pinned PowerShell file. Commit `0083c6f7c7725e026a7b2057c71e8e13e797b3bb` added Git attributes to preserve source bytes, passed both required GitHub CI jobs and merged via branch protection.

## Safe recovery contract

1. Check the exact PR identity, base, head, merged flag, historical merge SHA, successful full Windows and offline GitHub CI on the exact PR head.
2. Verify current GitHub main remains **protected** and that PR #708's merged SHA is an ancestor (not necessarily identical) of the current tip; reject divergence.
3. Independently fetch the actual current GitHub main and PR #708 reviewed head. Compare Git blobs for each of the four reviewed files at PR head, historical merge commit and current main. Reject a modified/missing file.
4. Attest unchanged source checkout and original independent QA receipt. Do not discard unreviewed data. Require owner machine and signed source-pinned PowerShell task.
5. Pause the owner task, restore only the four byte-attested already-published changes from the original unused successor, and invoke the independently certified `verified_git_integration_v1.py --mode continue --ci-recovery` to refresh from protected main. Re-enable owner task even if the operation fails.
6. Only restart the normal source-pinned, quota-accounted long-horizon development after the successor base and worktree are verified. Never bypass protected merge, force-push, manually publish student-facing content or replay uncertain AI requests.

## Observed 3 December 2026 result

At 23:36 MYT, the machine-local recovery completed with `SUCCESSOR_BASE_REFRESHED` and `RECONCILED_AND_RESTARTED`. The successor's HEAD was `10f8658633a6255912db68dea2a85a94931b3dbe` with a clean working tree. The one-time follow-up scheduled task auto-disabled and the regular `MicroGen_AI_Web_Yoga6_LongHorizon_Autonomous_v12` task was re-enabled and started. At 23:36:52 the regular controller invoked independent native QA on the refreshed tree. This confirms the source-recovery fix and QA dispatch, **not yet a new Codex model-writing launch or G2/G3 academic acceptance**.

## Provenance

The reproducible finalizer is `scripts/Finalize-Yoga6V12-AfterProtectedMergeV1.py`, and its exact-byte owner guard is `scripts/Run-Yoga6V12-PostMerge-Guard.ps1`. Regression tests cover protected ancestry, CI failure, divergence, reviewed-source blob equality and byte pins. Machine-local source/pins are under `%LOCALAPPDATA%/Microvid/MicroGen_AI_Web_Work_v3/V12DriftRecovery_20261203/`. No unattended fix is permitted to bypass academic verification or change model quotas.
