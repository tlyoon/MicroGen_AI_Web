# Yoga6 DEV continuity and exact-head integration

This is the Yoga6 implementation amendment to the v7.1 development contract. It applies to branch `work/yoga6-queue-replenishment-v4` in `queue-replenishment-dev-v4`, starting at `6c8db7065014af9d546e3278df36202f2ce10d92`. The installed `supervisor-dev` checkout is the frozen v1 source.

## Operating loop

1. Attest physical Windows Yoga6, token SID, branch, exact HEAD, the reviewed manifest, and the dedicated journal. Native mode also requires a clean checkout. Proof mode can use explicitly pinned ancestor source with the current reviewed runtime, and has a separate journal. Prepare each manifest at its content address so successive reviewed heads can use the same journal without replacing older approvals.
2. Reconcile old claims under the Windows byte-range owner lock. Consume a completed receipt against its original token and evidence hashes. Resume an undispatched claim using its original token. Quarantine a started claim with an uncertain outcome and continue independent work. The Windows Job Object bounds the lifetime of the entire worker process tree.
3. When eligible work runs out, the same cycle probes the source-grounded rules in [the reviewed discovery catalog](yoga6_dev/discovery_v2.json). Each rule pins the original Git commit, source blob, source SHA-256, line range, offline repair, independent test and expected result. Automatic admission requires the exact source and a segregated pytest run with the expected assertion failing and the control passing. A content-addressed proposal and the append-only admission map bind the source head and branch, task ID, fingerprint, dependencies, provider authorization, proof hashes and failure policy.
4. Dispatch at most two workers per invocation. Each worker archives the exact Git source in an attempt directory, independently reproduces the failure, applies only its reviewed one-file change, and runs the independent contract and existing regressions. A verified receipt pins the nonempty source-and-test diff, exact repaired file, original test, process identity and red/green logs. The source checkout remains separate from worker output.
5. On the next tick reload the same journal. Never readmit an earlier task ID, overwrite a running claim, or dispatch an admission pinned to a different source head. One carried-forward ledger preserves original Codex attempts, reservations and quota backoff. V2 discovery and worker dispatch are provider-free. A repeated blocker fingerprint escalates with the original reason. The two most recent completed V2 invocation records share one atomic file, and all original attempt receipts remain available.

Discovery uses bounded reviewed probes to qualify genuine defects from current source. A new defect, changed source bytes, external issue text, historical reply or unauthenticated CI result needs review before becoming a rule. Keep the original commit and Git path/range, minimal independent failing test with a valid control, reviewed source change, regressions and authorization together. GitHub issue/CI intake requires authentication, exact repository identity and proof against the admitted source. A report of `NO_SAFE_NEW_CODE_CANDIDATE` or `REVIEW_GATE_HELD` is an intake disposition. Open academic gates require independently obtained real source, acoustic or encoded-video evidence.

## Historical failures that shape this design

| Evidence | Persistent rule |
| --- | --- |
| October missing graphics, incomplete acoustic QA, stale output, shared browser ports and interrupted FFmpeg | Require original inputs, independent coverage, exact artifact identity and distinct ownership at the affected stage. |
| v7.1 read-only executor and daemon can resume offline actions. The separately owned author and protected promoter do their own source synchronization, admission and deployment. | Run a native worker with durable claim and source/test evidence before reporting development progress. Keep protected promotion and academic review as separate authorities. |
| The finite code catalog exhausted. The academic frontier staged `academic_recovery_work_items_v1` without a worker consumer. | Replenish on exhaustion under one lease using executable, reviewed red probes and advance independent tasks. Preserve a specific review hold where evidence is unavailable. |
| Original browser claims could time out or lose response formatting. A zero-byte capture and a malformed response both left possible-Send ownership intact. | Preserve original claim and reply history. Recover applicable engineering work from independent tests without replay. |
| Changed receipt bytes and technical updates could fabricate acceptance progress or suppress a stall. G2 read failures could strand valid G3 work. | Verify original content address, scope and accepted counts. Keep technical evidence and acceptance separate, with prior high-water marks and explicit unknown observations. |
| The installed v1 Yoga6 task verified four local repairs and then had an exhausted reviewed queue. | Carry the four proof chains and model ledger forward. Demonstrate a new dispatch and subsequent cycle with real source and tests before native cutover. |

The original v7.1 contract, architecture audit, decision record and G2/G3 traceability are in the local `.work_handoff_v4` packet. Source paths and entry points are tracked in the [recovery registry](../selenium_pipeline/recovery_registry_v1.json).

## Windows proof and Git gate

On physical Yoga6, use a fresh dedicated sibling `y6v2-*` state path and the intended candidate commit. The fixture SHA below is the exact defective ancestor used for the two zero-provider jobs. Retain the printed manifest hash and both invocations.

```powershell
$head = (git rev-parse HEAD).Trim()
$proof = Join-Path (Split-Path -Parent $PWD.Path) 'y6v2-native-proof'
$pin = python -B -E -s -m selenium_pipeline.development_yoga6_dev_supervisor_v2 prepare $proof $head --proof --fixture 6c8db7065014af9d546e3278df36202f2ce10d92 | ConvertFrom-Json
python -B -E -s -m selenium_pipeline.development_yoga6_dev_supervisor_v2 run $pin.manifest $pin.sha256
python -B -E -s -m selenium_pipeline.development_yoga6_dev_supervisor_v2 run $pin.manifest $pin.sha256
```

The first invocation must show two verified worker claims. The second must show zero dispatches with the same claims and evidence. Run the v1 and v2 supervisor, G2/G3 scheduler/frontier and continuity fault tests on the exact candidate. If the managed Git index is read-only, verify the complete patch against its pinned base and hand it to the Yoga6 operator. After an authorized operator commits, use a new feature branch on the verified repository. Reconfirm the PR head against the commit and test receipt, and require an approved review and that exact PR head's newest successful Windows workflow attempt. Require both `offline-regressions` and `Full offline suite (Windows, Python 3.12)` plus any other active branch-protection requirements. Any changed head requires fresh proof and CI. Protected merge follows the existing repository approval.

## Guarded native switch

`Switch-Yoga6DevSupervisorV2.ps1 -Mode Plan` checks pinned v1/v2 manifests, the original interactive SID, and both V2 fixture cycles. The Python interpreter and runtime hashes must match the target. Native activation additionally requires a clean committed candidate, authenticated approved exact-head CI and native Windows regressions. It updates only the existing named task, preserving its SID, ACL, triggers and limit. The script disables admission, confirms no active instance, carries forward audited original claim IDs, receipts and budget records to an atomic new journal, and verifies the updated task before enabling. A pre-enable error restores the original task definition, with the v1 checkout and journal available for recovery. Treat a prepared-but-inactive V2 journal as evidence. Inspect its receipt before any further cutover.

Use the original native account for the cutover and attest the named task's first two subsequent outcomes. When an authenticated identity, exact-head CI, native access or fixture proof is absent, leave v1 active and record the blocking condition. G2 and G3 academic acceptance stay unknown without separately verified original evidence.
