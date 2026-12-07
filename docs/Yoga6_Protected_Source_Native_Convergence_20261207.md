# Yoga6 protected-source and native-runtime reconciliation

## Root cause

Windows Task Scheduler invokes the installed V12 PowerShell controller. The existing root task was read back with a five-minute interval, the original User principal, and the IgnoreNew instance policy. Its original order was owner and repository policy checks, native guard/helper/integrator SHA checks, controller mutex, protected-merge helper, cross-session inventory, Zeno observer, and then a guard that pins the runner, prompt, integrator, and test. The runner eventually enters the reviewed selector. The selector checks the owner checkout against GitHub and compares the already-running native integrator to a Git blob from that exact main. The two scopes can disagree while each check is individually correct. A native package from yesterday can pass all its own pins and then fail the comparison to today's source. There was no convergence step above either hash boundary.

PR #737 repaired post-Codex integration and recorded an external, guarded five-file cutover. PR #750 repaired clean-checkout CRLF handling and synchronized the acyclic registry/pin graph. PR #753 replenished the reviewed G2/G3 frontier, #754 corrected the Zeno observer's engineering signal, and #756 reconciled changing open-PR inventories without remote writes. Each repair served a different entrypoint. Each registry append itself changed the integrator, runner, V8 guard, V10 signed-wrapper expectation, and V12 controller pins. Neither the dependency updater nor open-PR reconciliation installed an updated owner package. The one-time native watchers compared their configured PR/head and original package hashes before installation. A properly requalified PR could therefore strand its own watcher.

| Failure mode | Evidence from Yoga6 or the failure model |
| --- | --- |
| PR head and merge order changed | #751 merged at 15:37:45 UTC on 6 December. #750 merged at 15:54:53 UTC with final head `fc2255ebc71466356a574469c79f5233a3cca9e8`. The #750 watcher records repeated `PR_HEAD_DRIFT` and a manual installation at 07:21 MYT. |
| Same failure recurred after two more native repairs | #753's watcher reached cutover then reported `TASK_DISABLE_NOT_VERIFIED`. #754 installed at 10:48 MYT. #755 merged before #756. The final #756 head `9c7ee4417ea039a96ce1c48f7ebf97f39b8052a9` includes its former head `e87fe09dd79ad809ba0114a9b1f4e3bf210773c3` and the #755 squash parent. Run 47740032917 completed both exact-head Windows jobs by 03:18:29 UTC. The #756 watcher still reported `PR_HEAD_DRIFT` through 13:59 MYT. Its cutover receipt records the manual installation at 14:01:27 MYT. |
| Internally consistent native package was stale | The V12 scheduler log recorded successful merge-helper and Zeno calls against `0e730f5ffeb7b814f74d04336576d0155ec7696f`, followed by `CODEX_NATIVE_INTEGRATOR_REQUIRES_GUARDED_REFRESH` at repeated five-minute starts. A registry append propagates across the existing acyclic pin graph. |
| Git checkout conversion differed from the blob | The December 6 EOL investigation documented Git reporting a clean owner checkout with CRLF in source-pinned G2 files. Native reconstruction here always uses binary Git blobs. The selector's existing narrow CRLF compatibility rule still applies only to its source reads. |
| GitHub reads failed after native installation | At 14:02 MYT the scheduler reported `GITHUB_DISCOVERY_UNAVAILABLE`. Later scheduler lines also show `CODEX_PROTECTED_SETTLEMENT_HELD: GitHub read unavailable (gh exit 1)`. Those conditions require new read evidence. |
| Task was running while an installer attempted to suppress starts | The #753 hold above is recorded. The #756 installer explicitly switched to examining `Settings.Enabled` and separately checked the active controller process count. |
| Persistent Codex infrastructure and an older watcher were present | The owner readback found two Codex `app-server` processes, one `exec` worker, and the enabled PR #725 post-merge guard. The idle gate recognizes the app-server command verb, treats the exec process and unreadable Codex command lines as busy, and detects obsolete watchers by task name or action. |
| Process exit, sharing violation, dirty owner, altered native bytes, or main advances at cutover | The historical installers contain checks for these conditions. A historic crash or discarded work is unverified. The independent Windows tests inject these faults against real Git checkout and native fixture bytes. |

The local evidence sources include `Yoga6PinnedEOLRepair_20261206/pr750_auto_cutover_watcher.log`, `Yoga6DynamicFrontier_20261207/pr753_auto_cutover_watcher.log`, `Yoga6ZenoEngineering_20261207/pr754_auto_cutover_watcher.log`, `Yoga6PRInventoryRepair_20261207/pr756_auto_cutover_watcher.log`, the `pr756_native_cutover/receipt.json` and `Yoga6PR737NativeIntegratorCutover_20261205/native_cutover_receipt.json`, and `LongHorizonV7_20261201/v12_autonomous_scheduler.log`. GitHub's PR, Git tree, comparison, and Windows job records supply the independent merge evidence.

## Scheduler and trust boundary

The adopted Yoga6 scheduler enters `yoga6_native_reconcile_v1.py` from an owner-controlled bootstrap directory. The task action pins the installed reconciler SHA-256 before Python starts. The reconciler checks the separately pinned copy of the repository's integrity updater and runs its existing byte graph verifier. It never imports candidate Python as part of candidate verification. The new primary scheduled task owns recovery and controller execution. The original scheduled dispatch task stays physically disabled. A restarted scheduler can therefore recover an interrupted installation even when all mutable native payload files were replaced. The existing owner SID checks and the V12 guard pins still execute after reconciliation.

1. Take the cross-process Windows byte-range lease. Validate the original owner, canonical paths, disabled legacy task, idle processes and clean owner index. The bootstrap owns the lease through the controller child lifetime.
2. Observe protected main, read back strict admin-enforced branch protection and GitHub Actions job bindings, and obtain any missing local Git objects through the fixed GitHub URL. Observe the first-parent squash chain starting at the installed checkpoint. For each merge, discover its unique closed, merged PR by merge commit. Verify its final head, parent, full feature/squash tree equality, feature ancestry at the exact parent, and the active workflow identity. Verify the same successful workflow attempt supplied both Windows jobs on that exact head before the merge, then reread the PR identity. Inspect the protected change-review manifest and changed independent test wherever the repository contract requires one.
3. Reconstruct the package directly from verified Git objects. The built-in destination map contains the original five payload files, the native integration test, and the protected merge helper. Verify the original installed bytes, exact updated graph and helper SHA, the unchanged authorized prompt pin, historical registry prefix, and append-only registry entries. The V10 signed-wrapper expectation is checked in the source graph. A different installed guard, prompt, helper, or test is a hold.
4. Recheck strict branch protection, main, owner source and idle state. Persist a SQLite `PREPARED` transaction with the old/new native hashes, original owner SHA, target merge SHA and per-PR proof. Replace changed payload files using same-directory, flushed, atomic Windows moves. Verify the whole installed package. Recheck main and run a guarded `git merge --ff-only --no-overwrite-ignore` to the **verified commit SHA**. Verify the owner checkout again, then commit the journal. Audit and release records contain engineering evidence only.
5. On interruption, reconstitute pristine old and candidate bytes from the local Git objects and the durable intent. A clean old owner permits restoration of verified old bytes. A completed fast-forward and exact new package permit finalizing the pending checkpoint. Unknown bytes, an unexpected owner tip or a dirty checkout require review. A later protected main blocks dispatch of the previous snapshot, then the next cycle verifies the longer chain. Recovery does not rewind a ref or recreate a GitHub operation.
6. After convergence and a fresh owner/native/main recheck, the scheduler starts the tracked controller with the reconciled commit identity. The existing integration helper attests and extends its own legacy journal using its externally advanced successor recovery. Existing protected merge, session bootstrap, Zeno, quota, exact task claim, and scientific acceptance gates still apply. Reconciliation uses bounded GET retries and records a typed hold. The controller holds on a failed merge-helper or session-bootstrap read before continuation.

The stable root does not rotate on its own. Changing the bootstrap entrypoint or shared pin-policy verifier requires a reviewed owner enrollment with new pinned task action bytes. Ordinary controller, runner, integrator, registry and guard releases converge through GitHub without a changed task action. GitHub and the local filesystem cannot participate in a single atomic transaction. The local writes always target a full independently verified protected commit. Scheduler exclusivity, idle checks and the final main reread prevent dispatch on an observed stale snapshot. Administrative edits and arbitrary non-cooperating same-owner writes lie outside this transaction boundary. Keep the task, executable directories, journal and fixed tool installations owner-controlled.

## Independent Windows acceptance

The independent test creates a Windows Git origin and clean owner clone, an NTFS native tree, GitHub GET fixtures tied to real Git tree IDs, and a SQLite journal. It installs successive runtime releases with independent PRs landing first, and asserts both the exact protected head/job bindings and destination byte equality. Negative witnesses cover changed closed heads, older CI, late CI, weakened branch protection, unequal trees, moving main, dirty and hidden-index source, unknown CRLF native bytes, occupied workers, Windows replacement failure, restart before and after fast-forward, and competing processes. The academic and owner fixture ledger bytes are checked after every transaction test.

Run the tests and the read-only live audit from the isolated worktree. Use a fresh test directory with write access if the pytest temporary directory belongs to the owner.

```powershell
python -m pytest -q tests/test_yoga6_native_reconcile_v1.py
python -m unittest -v tests.test_universal_development_contract_v1 tests.test_registry_pin_dependency_graph
python scripts/Refresh-MicroGenRegistryIntegrityPins.py --check --repo .
python -B -I scripts/yoga6_native_reconcile_v1.py --audit --repo . --since da59a154871fcee812d4c581d4bf45cc013b3779
```

### Read-only checkpoint on Yoga6

Protected main advanced from `0e730f5ffeb7b814f74d04336576d0155ec7696f` to `39548febfb30d88ac463319317398aa6dd449a74` during development. The isolated branch was fast-forwarded to the latter. The authenticated read-only audit returned `READ_ONLY_PROTECTED_RELEASE_VERIFIED` on this first-parent chain, including full tree equality, the tested parent, and both Windows jobs on each closed PR head before its merge.

| PR | Exact tested head | Protected squash | Windows run |
| --- | --- | --- | --- |
| #749 | `3af34d4def783e35b272141a430297a766f2dc3d` | `da59a15` | [47661562436](https://github.com/tlyoon/MicroGen_AI_Web/actions/runs/47661562436) |
| #751 | `69d248c7041f798d5554b2208adf2531d942615b` | `ec90430` | [47666555217](https://github.com/tlyoon/MicroGen_AI_Web/actions/runs/47666555217) |
| #750 | `fc2255ebc71466356a574469c79f5233a3cca9e8` | `5b0a638` | [47668376811](https://github.com/tlyoon/MicroGen_AI_Web/actions/runs/47668376811) |
| #752 | `8414cad3995e899ace0ae0e25afa5c121640b9c0` | `3a3b03e` | [47716624825](https://github.com/tlyoon/MicroGen_AI_Web/actions/runs/47716624825) |
| #753 | `3b5a1635687d865763c6c6b6d3071fd3912453d6` | `2463e6a` | [47733010840](https://github.com/tlyoon/MicroGen_AI_Web/actions/runs/47733010840) |
| #754 | `681640f31c3d8ef60d8f25e1306e2bedaacb31f5` | `622632a` | [47736596207](https://github.com/tlyoon/MicroGen_AI_Web/actions/runs/47736596207) |
| #755 | `ea00ab053d6f73370e686ab61d0838ae8f4b45b2` | `43405e9` | [47738370316](https://github.com/tlyoon/MicroGen_AI_Web/actions/runs/47738370316) |
| #756 | `9c7ee4417ea039a96ce1c48f7ebf97f39b8052a9` | `0e730f5` | [47740032917](https://github.com/tlyoon/MicroGen_AI_Web/actions/runs/47740032917) |
| #757 | `eb83228f14c99daf1fe2cdd3c86ace39618c9c8a` | `39548fe` | [47763008260](https://github.com/tlyoon/MicroGen_AI_Web/actions/runs/47763008260) |

All seven installed payload files and the continuation prompt matched the protected tip's reconstructed identities in a separate binary readback. The sandbox read returned HTTP 401 at the full protection endpoint and preserved the verified public evidence in a typed hold. Rerunning through the existing owner GitHub connection confirmed strict freshness, administrator enforcement, linear history, both checks bound to GitHub Actions, and disabled force pushes and branch deletion. The checkpoint records the existing installation and public release history. Deployment and worker-start evidence for this change belong to a later authorized rollout.

The final reconciler passed 26 Windows tests, the selected G2/G3 source-only suite passed 14 tests, and the universal contract and all eight registry pin edges passed verification. The broader Yoga6 run reported 470 passes and 72 skips, with one unchanged native Codex CLI probe failing against the host's installed 0.174.0. That probe passed when rerun using the digest-verified 0.172.0 release in temporary storage. The repository-wide run stopped at collection on the sandbox's inaccessible `G:\My Drive` fixtures and missing Selenium dependency. The two known pdfLaTeX test modules were excluded.

## Subsequent protected integration and one-time adoption

The commands below belong to a separately authorized rollout after the local checkpoint. Use the existing review and Windows CI process from an isolated branch. Obtain the PR number after creation and let GitHub complete both jobs on the latest exact head and base.

```powershell
git push -u github HEAD
$reviewBody = 'C:\path\to\reviewed-pr-body.md'
$mergeReceipt = 'C:\path\to\protected-merge-receipt.json'
$branch = git branch --show-current
gh pr create --repo tlyoon/MicroGen_AI_Web --base main --head $branch --title 'Fix Yoga6 protected-source and native-runtime reconciliation' --body-file $reviewBody
$prNumber = gh pr view $branch --repo tlyoon/MicroGen_AI_Web --json number --jq '.number'
gh pr checks $prNumber --repo tlyoon/MicroGen_AI_Web --watch --required
python -m selenium_pipeline.development_ci_gated_merge_v1 --pr $prNumber
python -m selenium_pipeline.development_ci_gated_merge_v1 --pr $prNumber --merge --receipt $mergeReceipt
```

Run the full read-only release audit as the original Yoga6 owner with credentials that can read the protection endpoint. Record the verified adoption commit SHA. Take an owner copy of the old task XML, disable the legacy V12 task and the obsolete Yoga6 PR cutover watchers, and verify that no controller, watcher or model worker is still running. Use the owner branch's exact installed release checkpoint from the existing guarded installation receipt as `$installedMain`. Use the approved merge as `$releaseMain`, after checking its audited tree. Obtain the two root files in binary form from the protected Git objects. Use a new directory for the first enrollment.

```powershell
$verifiedRepo = '<clean checkout with the audited protected release objects>'
$installedMain = '<SHA from the existing guarded native cutover receipt>'
$releaseMain = '<audited adoption merge SHA>'
$root = 'C:\Users\User\AppData\Local\Microvid\MicroGen_AI_Web_Work_v3\ProtectedNativeBootstrapV1'
$python = 'C:\Users\User\miniforge3\python.exe'
$oldTask = 'MicroGen_AI_Web_Yoga6_LongHorizon_Autonomous_v12'
$newTask = 'MicroGen_AI_Web_Yoga6_Protected_Native_Bootstrap_v1'
New-Item -ItemType Directory -Path $root -ErrorAction Stop | Out-Null
Export-ScheduledTask -TaskName $oldTask | Set-Content -LiteralPath (Join-Path $root 'previous-task.xml') -Encoding Unicode
Disable-ScheduledTask -TaskName $oldTask -ErrorAction Stop | Out-Null
if ((Get-ScheduledTask -TaskName $oldTask).Settings.Enabled) { throw 'LEGACY_TASK_STILL_ENABLED' }
$obsoleteCutovers = @(Get-ScheduledTask | Where-Object {
    $_.Settings.Enabled -and ($_.TaskName -match '^MicroGen_AI_Web_Yoga6_PR[0-9]+_PostMerge_AutoCutover$' -or
        ($_.Actions.Arguments -join ' ') -match 'pr[0-9]+_auto_cutover_watcher|Run-(?:Yoga6V12|PR[0-9]+)-PostMerge-Guard')
})
$obsoleteCutovers | Select-Object TaskName,TaskPath
$obsoleteCutovers | Disable-ScheduledTask -ErrorAction Stop | Out-Null
$extract = @'
from pathlib import Path
import subprocess, sys
repo, commit, folder = sys.argv[1:]
for name in ("yoga6_native_reconcile_v1.py", "Refresh-MicroGenRegistryIntegrityPins.py"):
    body = subprocess.check_output(["git", "-C", repo, "cat-file", "blob", f"{commit}:scripts/{name}"])
    with (Path(folder) / name).open("xb") as out:
        out.write(body)
'@
$extract | & $python -B -I - $verifiedRepo $releaseMain $root
if ($LASTEXITCODE -ne 0) { throw 'BOOTSTRAP_EXTRACTION_FAILED' }
$entry = Join-Path $root 'yoga6_native_reconcile_v1.py'
$engineHash = (Get-FileHash -LiteralPath $entry -Algorithm SHA256).Hash
$policy = Join-Path $root 'Refresh-MicroGenRegistryIntegrityPins.py'
$policyHash = (Get-FileHash -LiteralPath $policy -Algorithm SHA256).Hash.ToLowerInvariant()
& $python -B -I $entry --enroll $installedMain --policy-sha $policyHash
if ($LASTEXITCODE -ne 0) { throw 'BOOTSTRAP_ENROLLMENT_HELD' }
& $python -B -I $entry --converge-only --policy-sha $policyHash
if ($LASTEXITCODE -ne 0) { throw 'BOOTSTRAP_CONVERGENCE_HELD' }

$script = @"
if ((Get-FileHash -LiteralPath '$entry' -Algorithm SHA256 -ErrorAction Stop).Hash -cne '$engineHash') { exit 2 }
& '$python' -B -I '$entry' --scheduled --policy-sha '$policyHash'
exit `$LASTEXITCODE
"@
$encoded = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($script))
$action = New-ScheduledTaskAction -Execute "$env:WINDIR\System32\WindowsPowerShell\v1.0\powershell.exe" -Argument "-NoProfile -NonInteractive -WindowStyle Hidden -EncodedCommand $encoded"
$prior = Get-ScheduledTask -TaskName $oldTask
if ([string]$prior.Settings.MultipleInstances -notin @('IgnoreNew','2')) { throw 'VERIFY_SCHEDULER_EXCLUSIVITY' }
Register-ScheduledTask -TaskName $newTask -Action $action -Trigger $prior.Triggers -Settings $prior.Settings -Principal $prior.Principal -ErrorAction Stop | Out-Null
Enable-ScheduledTask -TaskName $newTask -ErrorAction Stop | Out-Null
Start-ScheduledTask -TaskName $newTask -ErrorAction Stop
```

Read back the installed file hashes, the new task action and execution settings, the disabled legacy task, and the journal's committed release SHA. Observe the actual controller log and distinct reviewed worker start receipt before reporting dispatch. Retain the bootstrap logs and repeat verification after two distinct protected merges reach Yoga6 unattended. A trigger or converged SHA alone is insufficient.

If the first activation stops after a successful enrollment, resume with `--converge-only` using the same verified bootstrap files and journal. The scheduled bootstrap also reads this journal on every restart. A hold for altered trust-anchor source requires a separate reviewed anchor rotation under the disabled payload boundary.


### First production enrollment blocked by a read-only Git poll

On 7 December 2026 at 18:59 MYT, after protected PR #758 merged as `e12f321`, a guarded one-time migration exported and disabled the old V12 task, extracted the two bootstrap files from the exact protected Git tree, and attempted baseline enrollment. Enrollment safely stopped at `LEGACY_TASK_ENABLED_OR_OWNER_WORKER_ACTIVE`. An independent PowerShell process witness established that a concurrent Git IDE process was executing `git -c safe.bareRepository=explicit -c core.hooksPath=NUL -c core.fsmonitor=false rev-parse --verify --quiet HEAD`, a non-mutating command. The previous predicate treated **all** Git processes as writers, so regular polling could indefinitely block the new updater even when all protected native bytes and the owner branch were intact. No source package replacement or GitHub write occurred. The old scheduled task was re-enabled after all seven native hashes and its clean owner head were rechecked, and the uncommitted staged bootstrap was archived without discarding its evidence.

The recovery corrects the idle predicate through an anchored executable/subcommand allowlist for known read-only Git inspection. Mutating and unknown Git commands, unreadable process commands, genuine Codex execution and legacy watcher tasks remain installation blockers. `tests/test_yoga6_native_readonly_git_idle_v1.py` executes the actual PowerShell gate on a Windows runner with the observed Git command and negative Git writer fixtures. The existing protected main, exact-head Windows CI, native pin graph, append-only registry, transaction journal, rollback and owner clean-worktree invariants remain mandatory. Since the original bootstrap was **not enrolled**, the next guarded adoption must extract the new reviewed anchor from its final protected merge, not rotate an already active anchor in place.
