# Zenbook owner enrollment and first native run

The owner guard operates on `\MicroGen_Zenbook_EngineeringSupervisor_v1` in the local Scheduler root. The separate task runs one isolated Python 3.12 action as the enrolled limited interactive Zenbook owner. The initial definition is disabled with zero triggers, `IgnoreNew`, zero restarts and a 120-second limit. Windows' default AC power requirements apply. [Original enrollment and inventory](MicroGen_Zenbook_Native_Supervisor_Enrollment_20261211.md)

## Release prerequisites

Use the current protected squash commit containing the owner identity repair, its exact merged tree, and both required Windows jobs from that release's PR. The release guard reads the current protected branch and its required check names, verifies the squash parent and head tree with the existing merged-CI authority, and binds the installed checkout byte for byte. If the Actions run omits its PR/base association, the guard needs read access to the original checkout logs from both required jobs. Both logs must identify the same test merge commit with the exact base, head and tree. The native owner uses the existing authenticated GitHub CLI for this read. [Original executor PR #770](https://github.com/tlyoon/MicroGen_AI_Web/pull/770)

Run these steps from a local Zenbook PowerShell console as the ordinary owner whose Windows profile is `C:\Users\tlyoo` and whose enrolled SID ends in `1001`. Keep the laptop on AC power and the owner session signed in. The guard expects Git and GitHub CLI in their standard Program Files paths and the direct Python image in the enrolled owner's `Python312` directory.

### Read-only installation preflight

Review and retain this preflight with the exact release SHA and installation paths before creating directories, cloning source, or copying the guard.

1. Confirm the native machine, Windows token SID, non-elevated interactive session, and registered profile. Use `[Environment]::MachineName` and the current Windows identity. Inspect literal paths starting at the volume root. Hold on reparse points, unexpected ownership, a hard-linked guard or a nonlocal volume.
2. Read the existing parent and prospective creation directory with `Get-Acl -LiteralPath` and capture their owner and DACL SDDL. Require a readable, non-null DACL. For a fresh install the creation directory is the `BrilliantContentGenerator` parent. For staging in a verified installation it is the existing controller root. Inspect explicit and inherited ACEs using `GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier])`. Any allow ACE that can reach new files or directories via `ObjectInherit` or `ContainerInherit` must name the enrolled owner, `SYSTEM`, or `BUILTIN\Administrators`. Include `InheritOnly` ACEs in this prospective check. A `CREATOR OWNER` placeholder is acceptable only when it is inherit-only and resolves to the verified owner for all created objects. Hold if any other principal may replace the creation directory or delete or replace the controller through the parent, including via `DeleteSubdirectoriesAndFiles`, `ChangePermissions`, or `TakeOwnership`. An unreadable descriptor or ambiguous effective access also holds. Capture and preserve the parent's original descriptor.
3. For an existing tree, match the original ACL repair receipt and re-read ownership and ACLs on the root and every staged or reused input, including hidden `.git` paths, `state` if present, and `owner-guard`. Expect only the enrolled owner, `SYSTEM`, and Administrators on the restricted tree. Validate prospective inheritance before creating anything, then recheck new objects and the parent's descriptor before starting the guard. An unexpected ACE holds installation pending an independently approved owner ACL plan.

### Stage the protected release

For a fresh installation, run this block after the preflight. For an existing installation, use the procedure below.

```powershell
# Set these from the independently verified protected release.
$ReleasePr = <release PR number>
$ExpectedMerge = '<protected squash SHA>'
$Root = Join-Path $env:LOCALAPPDATA 'BrilliantContentGenerator\zenbook-engineering-v1'
if (Test-Path -LiteralPath $Root) { throw 'Inspect the existing enrollment and original journal' }
$null = New-Item -ItemType Directory -Path $Root
$null = New-Item -ItemType Directory -Path (Join-Path $Root 'owner-guard'), (Join-Path $Root 'state')
$Source = Join-Path $Root 'source'
$Git = 'C:\Program Files\Git\cmd\git.exe'
& $Git -c core.autocrlf=false clone -c core.autocrlf=false --no-tags --single-branch --branch main https://github.com/tlyoon/MicroGen_AI_Web.git $Source
if ($LASTEXITCODE -ne 0) { throw 'Source clone failed' }
$Installed = & $Git -C $Source rev-parse HEAD
if ($LASTEXITCODE -ne 0 -or $Installed -cne $ExpectedMerge) { throw 'Protected main changed' }
$Guard = Join-Path $Root 'owner-guard\Enter-ZenbookNativeSupervisor.py'
Copy-Item -LiteralPath (Join-Path $Source 'scripts\Enter-ZenbookNativeSupervisor.py') -Destination $Guard
```

For the previously verified tree with no enrollment, reuse the restricted root. First record that `owner-guard\enrollment.json`, `state\owner-executor`, and the exact root Scheduler task are absent. An absent or empty `state` is expected. An inaccessible path, any journal or plan, or any unexpected state holds the cutover. Use a read-only Scheduler `Schedule.Service` connection and `GetFolder('\').GetTask('MicroGen_Zenbook_EngineeringSupervisor_v1')`. Only the exact `GetTask` file-not-found COM HRESULT `0x80070002` establishes absence. A returned task or any other failure requires reconciliation before cutover.

Keep the original source and owner guard, including the earlier native identity and ACL evidence. Clone the new protected release under a new `source-next` directory inside the restricted root using the same clone options above. Require the exact release SHA and tree before copying the guard into a fresh `owner-guard-next` directory. Confirm the staged ACLs and verify the staged checkout byte for byte against its Git tree and the guard against the tracked file. In the same ordinary owner console, recheck task and plan absence and parent security immediately before the cutover. Rename the old `source` and any old `owner-guard` to unique archive names in the same root, then rename the verified staged directories to `source` and `owner-guard`. Keep the archive paths and source hashes in the local cutover record. If a step is interrupted, inspect the exact directories, task and hashes before resuming. Create `state` if absent after verifying its inheritance. The initial plan and journal are created by `prepare` below.

### Verify identity and prepare the exact plan

With the exact new release in place and its ACLs checked, run the read-only identity entry point first. It checks the enrolled owner and controlled paths, confirms the current protected source, and emits `ZENBOOK_OWNER_IDENTITY_VERIFIED` with the machine, SID, session, boot and source manifest digest. It returns before opening Scheduler or writing plan or journal state. A machine, SID, profile, session, elevation or ACL hold identifies which native reading to inspect. A bridge failure, unexpected stderr, invalid record or timeout requires inspection of that exact read-only process. Keep the original bytes under owner custody. Scheduler effects with pending intent still require readback.

```powershell
$Root = Join-Path $env:LOCALAPPDATA 'BrilliantContentGenerator\zenbook-engineering-v1'
$Guard = Join-Path $Root 'owner-guard\Enter-ZenbookNativeSupervisor.py'
$NativePython = Join-Path $env:LOCALAPPDATA 'Programs\Python\Python312\python.exe'
& $NativePython -I -B -S $Guard identity
if ($LASTEXITCODE -ne 0) { throw 'Owner identity held' }
$Until = [DateTime]::UtcNow.AddHours(2).ToFileTimeUtc()
& $NativePython -I -B -S $Guard prepare --pr $ReleasePr --valid-until-100ns $Until
```

Review the returned release, target inventory, full disabled XML, exact `enrollment.json` bytes and `plan_sha256`. Preparation stores independently read originals in the owner-local SQLite journal and installs the exact plan with exclusive create. The plan is scoped to this release and window. The console asks for the exact operation and reviewed SHA-256 on each separately guarded invocation.

```powershell
& $NativePython -I -B -S $Guard register_disabled
& $NativePython -I -B -S $Guard status
& $NativePython -I -B -S $Guard enable
& $NativePython -I -B -S $Guard approve-readback
& $NativePython -I -B -S $Guard start
```

Check for a verified disabled registration and the original full XML before enabling. The enable receipt must independently show `Ready`. Approve readback before the one-shot start. The `start` command retains a kernel handle while the actual scheduled child verifies its instance, command, PID, creation time, session, image and loaded source. A durable `ZENBOOK_FIRST_NATIVE_RUN_WITNESSED` receipt requires both loaded readback and independently witnessed exit zero. `status --watch` can observe the original instance if it is still live, or read a previously retained exit witness. `stop` requires a separate exact approval while the original instance is still running. It addresses that instance GUID using its original process identity.

For ambiguity, use `status` with the original plan and retain the journal and original XML. An operation marked `PENDING` receives readback only. A start without its original kernel witness remains held even if Scheduler later reports `Ready`. A replaced task, changed base, or expired plan requires reviewed owner reconciliation. Preserve `state\owner-executor\evidence_graph_v1\dependencies.sqlite3` and the original UTF-8 output bytes. PowerShell 5 text redirection can re-encode the output. For archival capture, inherit the owner's console stdin and stderr and capture stdout as bytes in a subprocess.

## Protected continuation

The first witnessed run is an enrollment acceptance. The production Codex successor remains held on original Zenbook evidence. The reviewed producer must verify the original global claim creation and remote readback, finite Codex charge and native launch, kernel start and terminal results with raw streams, exact candidate source, and independently produced QA. The existing postworker schema validates provider-free originals. The Codex-specific verifier and normalization are still required. The protected promotion, owner refresh and reviewed distinct dispatcher must then attest their own effects and actual successor start. The local test exercises the scheduled guard and native readback against a provider-free Scheduler fixture with a real Windows Python child. The existing offline custody test also witnesses a distinct fixture successor. [Custody and protected authority](MicroGen_Zenbook_Postworker_Reconciliation_20261211.md)

When rebasing the preserved finite Codex continuation candidate after this repair lands, retain the native machine read, early progress suppression, strict bridge output and read-only `identity` command as part of the owner executor. Preserve both recovery rules and reviewed handler mappings, regenerate the dependent native pins on the combined source, and rerun the identity transport and continuation regressions against that exact candidate.
