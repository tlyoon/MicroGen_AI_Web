# Yoga 6: automatic protected merge and development continuation

This engineering recovery targets the demonstrated failure where completed Yoga 6
Codex/Windows QA is followed by a draft PR, repeated AWAITING_PROTECTED_MERGE
polling, and no next source-development session.

## Installed operating path (2026-12-03, Asia/Kuala_Lumpur)

The owner-only Task Scheduler task MicroGen_AI_Web_Yoga6_LongHorizon_Autonomous_v12
runs on Yoga 6 every 10 minutes and uses the owner-pinned runtime in
C:\Users\User\AppData\Local\Microvid\MicroGen_AI_Web_Work_v3\LongHorizonV7_20261201.
The old V7 model launcher remains disabled to prevent duplicate model claims.
The continuation controller is scripts/Run-Yoga6V12AutonomousController.ps1,
and the PR gate is scripts/Yoga6ProtectedMergeAutoV1.py.

The pre-existing source-pinned verified integration controller remains the
authoritative source of CI evidence. The new gate first asks it to attest the
current branch/PR and the complete latest exact-head GitHub CI. Only on
AWAITING_PROTECTED_MERGE may it mark that verified PR ready and request
GitHub's normal protected auto/squash merge. It never sets review
approvals, bypasses protection, uses administrator override, or weakens CI.
If required GitHub review remains outstanding, the gate remains pending.
After GitHub confirms a normal merge, the original integrator verifies the
protected squash tree, preserves all recovery rules, and opens the successor
branch. The guarded model controller can then test/source-pin eligible work
and reserve the next authorized Codex session.

The recovery gate does not send a model request. The Codex controller retains
the original 10-per-local-day and 64-lifetime limits, provider usage/safety
refusal handling, exact SHA receipts, Windows regression tests, and protected
PR admission. Academic G2/G3 evidence and published student videos are not
automatically accepted or bypassed. Missing source evidence remains a real
blocker, not a reason to fabricate new academic acceptance.

## Evidence and regression

PR #700 merged through the normal protected GitHub path at
68f895cde407d565a8a29a491b15f22b28c4ba43.
The existing integrator then independently reported ROLLED_OVER to V12
with 176/176 recovery entries preserved.

tests/test_yoga6_v12_autonomous_controller.py covers
CI-held nonwrites, original PR source/repository identity, ready-to-merge
selection, normal protected merge, protection rejection, and foreign-PR
refusal. The runtime helper and scheduled-task wrapper are byte-for-byte
copies of the files installed on Yoga 6. The ongoing source-pin correction
for the V12 runner is maintained as separately testable V12 development work.

## Continued verification

A scheduled task or heartbeat alone does not count as code development.
Substantive advancement requires a new source commit, independent tests,
CI-compliant PR, verified GitHub merge, or a newly launched and source-pinned
Codex session. A blocked protected review must be reported precisely and
must not be bypassed. Production QA and model-cost constraints remain binding.