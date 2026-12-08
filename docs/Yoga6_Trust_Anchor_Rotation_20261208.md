# Yoga6 protected bootstrap trust-anchor rotation

The enrolled bootstrap pins the reconciler and the registry pin-policy checker in its encoded Task Scheduler action. PR #762 changes both. The installed reconciler holds at `BOOTSTRAP_TRUST_ANCHOR_ROTATION_REQUIRED` until the original Yoga6 owner authorizes one protected anchor generation. The rotation entrypoint lives in a separate protected checkout, outside the installed bootstrap.

## Owner approval and planning

Use a clean, isolated checkout of the exact live protected `main` containing this tool. Obtain its reviewed SHA-256 and the sibling reconciler's reviewed SHA-256 from the protected Git blobs. Verify those local bytes before invoking them. The owner must independently identify the existing root task `\MicroGen_AI_Web_Yoga6_Protected_Native_Bootstrap_v1`, confirm the interactive principal, triggers, settings and access control, and supply the digest of the original enrolled task XML. Hash `IRegisteredTask.Xml` encoded as UTF-16LE without a BOM. A known-good enrollment record or authorized owner review supplies this pin. The existing V12 task and obsolete cutover watchers must already be disabled and idle.

Use the original Yoga6 account, enrolled Python executable and a PowerShell terminal after active workers exit. Use a new checkout with Git CRLF conversion disabled so both scripts match their protected blob bytes. Choose a checkout path that contains none of the controller, worker or obsolete cutover executable names matched by the native idle gate.

```powershell
$rotationPython = 'C:\Users\User\miniforge3\python.exe'
$rotationTool = '.\scripts\yoga6_trust_anchor_rotation_v1.py'
& $rotationPython -B -I $rotationTool --plan --target $reviewedMain --old-task-xml-sha $enrolledTaskXmlSha --verifier-sha $reviewedReconcilerSha
```

The enrolled December 7 owner scheduler used a *verified historical* strict
PowerShell hash check with `Hash.ToLowerInvariant()` and lowercase SHA-256
operands. The rotation tool now accepts **only** either the originally
documented uppercase pin wrapper or this byte-exact verified lowercase variant,
and replaces precisely one old engine pin and one policy pin. Arbitrary script
changes, extra commands, wrong prior hashes and noncanonical Base64 still hold.

The protected GitHub history may include several independently CI-approved
anchor generations (e.g., controller followed by pin-policy improvement) before
a single owner cutover. The plan verifies the exact committed Git history,
strict branch protection, each merged PR's exact-head Windows CI and the real
GitHub anchor blobs for every distinct intermediate generation; it refuses
repeated/retired generations and bounds the number of transitions. Only the
final reviewed source bytes may be installed. This does **not** skip any
protected review or authorize historical model-send replay. The owner still
approves the exact final content-hashed plan before any change.

The plan writes only content-addressed evidence beneath `ProtectedNativeBootstrapV1/state/trust-anchor-rotation-v1`. It verifies the live protection rule, the first-parent protected squash path from the journaled release, the exact PR heads, trees and both Windows jobs, and the GitHub bytes of both anchors. That path must include #762 for the `aaef313` enrollment. Later protected merges on the path must pass the same proof, and the whole path must contain exactly one anchor transition. The plan records both sets of pins, the original task XML and security descriptor hashes, the journal and sidecar hashes, the package changes, and the original launch-ledger hash. A hold records the failed dependency. Plan evidence carries zero academic or dispatch authority.

The owner reviews the exact plan and explicitly authorizes applying its SHA-256. Use the verified hash from the approved plan, not the name of the newest file in the evidence directory.

```powershell
& $rotationPython -B -I $rotationTool --apply $reviewedPlanSha --verifier-sha $reviewedReconcilerSha
```

## Cutover and recovery

- Apply rechecks live evidence and takes a rollover lease separate from the reconciler's native lease. It preserves exact bytes of the enrolled anchors, task XML and security descriptor, SQLite journal and existing sidecars, and original launch ledger. It records the original native package's SHA-256 map.
- Apply disables only the enrolled bootstrap task. It replaces each changed anchor atomically while the task is disabled and verifies the pair before convergence. Only the two hash operands in the decoded PowerShell action may change. The task update keeps the task disabled, preserves its security descriptor and suppresses registration triggers. Readback verifies principal, triggers, settings and action. [Task Scheduler registration flags](https://learn.microsoft.com/en-us/windows/win32/api/taskschd/ne-taskschd-task_creation).
- The isolated child verifies the new installed reconciler bytes and runs its guarded converge-only path with the new policy pin and the reviewed main SHA. The child acquires the reconciler's native lease and is the only path to an owner Git fast-forward. The original journal rows, prompt and launch ledger must match, with a new COMPLETE row proving the exact release. Apply enables the existing bootstrap only after this verification. It makes no explicit task start.
- A preflight hold preserves the original runtime and scheduler state. After cutover begins, failures hold the verified task disabled wherever the Scheduler remains reachable and its identity can still be established. Restart with the same plan to finish a known partial anchor install. If convergence intent already exists, restart may accept independently verified completion, but will not invoke the child again. Missing backups, unknown bytes, unresolved native journal state, moving main after cutover, or uncertain enable require owner reconciliation. Keep all receipts and the task disabled. Do not restore anchor or journal bytes from backup over live files or rewind the owner checkout.
- Owner-controlled storage, GitHub protection-read access, and the independently reviewed plan are deployment prerequisites. A same-owner manual task start or administrative edit is outside the cooperative locks. A Scheduler outage or abrupt shutdown can prevent disable readback. Reconcile that state before restarting. Rotation cannot adjudicate a possible Send, authorize paid providers, or accept G2/G3 evidence.

## Windows acceptance

Run the rollover fixtures and existing native reconciler and idle regressions on Windows. Fixture success covers the transaction and shell classifiers. Real task registration and owner cutover acceptance require a separately authorized Yoga6 session with the exact protected release.

```powershell
python -m pytest -q tests/test_yoga6_trust_anchor_rotation_v1.py tests/test_yoga6_native_reconcile_v1.py tests/test_yoga6_native_idle_classifier_v1.py tests/test_yoga6_native_readonly_git_idle_v1.py
python -m unittest -v tests.test_universal_development_contract_v1 tests.test_registry_pin_dependency_graph
python scripts/Refresh-MicroGenRegistryIntegrityPins.py --check --repo .
```
