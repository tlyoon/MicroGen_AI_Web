# MicroGen_AI_Web — binding development-agent contract

**Applies to every ChatGPT/Codex/Selenium agent and every authorized Windows development PC**, including new sessions, worktrees, restarts, automated controllers and PRs. Read this file and the linked documents from the current protected GitHub `main` before modifying or publishing code. No chat session or PC may silently weaken them.

The binding [universal integration and continuation contract](docs/MicroGen_Universal_Verified_Code_Integration_and_Continuation_Contract_20261204.md) is enforced by [the tracked policy](development_specs/universal_verified_code_continuation_contract_v1.json), [the executable gate](selenium_pipeline/development_universal_integration_contract_v1.py), and Windows CI tests. It **adds to** the [original v7.1 long-horizon contract](https://docs.google.com/document/d/17g84vOa3B0GNRgle294BzpR8HQfe48ev/edit), the [Windows-only contract](docs/MicroGen_Windows_Only_Development_Regression_Contract_20261125.md), and the [exact-head protected merge contract](docs/MicroGen_GitHub_Exact_Head_CI_Gated_Merge_Contract_20261125.md).

**Mandatory cycle:** Develop in isolated current-main worktree → independent Windows tests and historical failure/fault-injection tests → source review → PR and BOTH exact-head Windows CI jobs → protected merge to main → verify merged files → guarded source refresh on affected owner PCs → select a DISTINCT dependency-ready authorized task → dispatch and verify an actual worker start → repeat.

A local test pass, commit, pushed branch, PR, enabled auto-merge, or merge without guarded source refresh **does not close the cycle**. If another PR advances main, refresh the isolated branch safely, rerun required tests and CI, then continue; never use stale CI, force-push, or replay uncertain remote operations. Reconcile terminal connection errors and historical successful repairs before creating any new model request. Preserve original source and receipts, owner/device scope, provider cost limits, scientific/audio/video/figure checks, and student-publication restrictions.

If safe work remains, execute its next stage or verify a persistent runner accepted it. A heartbeat alone is not an actual code-development dispatch. If no authorized next task exists or a genuine permission gate is encountered, record a precise durable `HELD` result. Do not ask for manual permission for an already-authorized nondestructive step.

**Before claiming success**, report separately: code written, independent tests passed, protected PR merged, owner PC refreshed, and next distinct task actually dispatched. Verify instead of assuming.

Preflight on every code-development startup: `python -m selenium_pipeline.development_universal_integration_contract_v1 --check --repo .`. Run `python -m unittest -v tests.test_universal_development_contract_v1` on Windows. GitHub branch protection remains the server-side release gate.
