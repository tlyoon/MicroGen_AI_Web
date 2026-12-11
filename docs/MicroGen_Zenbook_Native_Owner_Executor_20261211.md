# Zenbook owner enrollment and first native run

The owner guard operates on `\MicroGen_Zenbook_EngineeringSupervisor_v1` in the local Scheduler root. The separate task runs one isolated Python 3.12 action as the enrolled limited interactive Zenbook owner. The initial definition is disabled with zero triggers, `IgnoreNew`, zero restarts and a 120-second limit. Windows' default AC power requirements apply. [Original enrollment and inventory](MicroGen_Zenbook_Native_Supervisor_Enrollment_20261211.md)

## Release prerequisites

Use the protected squash commit containing this executor, its exact merged tree, and both required Windows jobs from that release's PR. PR #769 is the development base. The release guard reads the current protected branch and its required check names, verifies the squash parent and head tree with the existing merged-CI authority, and binds the installed checkout byte for byte. If the Actions run omits its PR/base association, the guard needs read access to the original checkout logs from both required jobs. Both logs must identify the same test merge commit with the exact base, head and tree. The native owner uses the existing authenticated GitHub CLI for this read. [PR #769](https://github.com/tlyoon/MicroGen_AI_Web/pull/769) · [Windows CI](https://github.com/tlyoon/MicroGen_AI_Web/actions/runs/48737668692)

Run the following later from a local Zenbook PowerShell console as the ordinary owner whose Windows profile is `C:\Users\tlyoo` and whose SID ends in `1001`. Keep the laptop on AC power and the owner session signed in. The guard expects Git and GitHub CLI in their standard Program Files paths and the direct Python image in the enrolled owner's `Python312` directory. Use a fresh owner-controlled directory. The guard checks for reparse points, shared writes and mismatched owners. Resolve pre-existing directories, ACL failures or a pre-existing task through the owner before proceeding.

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
$NativePython = Join-Path $env:LOCALAPPDATA 'Programs\Python\Python312\python.exe'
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
