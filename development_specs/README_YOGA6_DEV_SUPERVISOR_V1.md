# Yoga6 DEV supervisor

The v7.1 offline executor accepts read-only actions. It can finish at `BLOCKED_OR_AWAITING_EVIDENCE` while reviewed code repairs exist outside its plan. The historical native promotion cycle stages an inbox for a separate Selenium author. The academic frontier also stages a source item, with no worker consuming it on Yoga6. The Windows DEV supervisor connects an explicitly reviewed code catalog to actual workers and leaves native production owners and scientific evidence alone.

The catalog under `development_specs/yoga6_dev` pins source commits, repair inputs, independent tests and regression files. Its offline jobs repair bounded executor eligibility reporting, recovery from temporary executor lock contention, and plan identity validation for small recovery journals. Each worker reproduces the defect on a Git archive, changes the reviewed source path, then runs the independent contract and the historical regressions. A verified receipt contains the source blob and before/after hashes, the candidate diff hash, the worker PID, and test log hashes and counts. Ordinary failed tasks are quarantined so independent tasks can advance.

The Codex lane accepts a reviewed pure-Python job. The manifest pins the Windows SID, native `codex.exe` SHA, and Codex home inside that SID's registered profile. The worker sets `HOME`, `USERPROFILE` and `CODEX_HOME` from that identity. The native login probe checks cached ChatGPT authentication with stdin closed and records the outcome without retaining raw authentication output. It never copies credential files. The reviewed CLI is `codex-cli 0.172.0`. The worker submits one finite prompt to `gpt-6.2-sol` at `xhigh` over stdin, disables model tools and transport retries, and admits structured source through the existing pure-source AST policy and independent tests.

The live ledger permits one model-launch reservation per rolling 24 hours. A confirmed quota can retry once after both the local window and the provider's retry time. A failed local login check can retry once after 24 hours. An uncertain previous process is quarantined without replay. Token usage and session IDs are saved when reported. Provider request counts and costs require provider evidence. The supervisor dispatches zero Gemini browser Sends and has no Gemini API or student release operation.

## Prepare and prove on Yoga6

Run from the isolated `supervisor-dev` checkout on `work/yoga6-persistent-supervisor-v1`. Supply the exact reviewed DEV `HEAD` and optionally the absolute native `codex.exe` path. The pinned starting source is `f8cf2066cfab7edfea9fd33abfccfc82eb9b51b9`, based on GitHub main `56b3c82f143b794a09a2a45459d98be7f5ecfbb3`. The manifest also pins the working runtime bytes, allowing a reviewed working diff on that exact base when the sandbox denies the Git index lock.

```powershell
$head = 'f8cf2066cfab7edfea9fd33abfccfc82eb9b51b9'
$module = 'selenium_pipeline.development_yoga6_dev_supervisor_v1'
$m = python -B -E -s -m $module prepare --head $head | ConvertFrom-Json
python -m pytest -q --disable-plugin-autoload tests/test_development_yoga6_dev_supervisor_v1.py
.\scripts\Invoke-Yoga6DevSupervisor.ps1 -Manifest $m.manifest -Sha256 $m.sha256 -Proof
.\scripts\Invoke-Yoga6DevSupervisor.ps1 -Manifest $m.manifest -Sha256 $m.sha256 -Mode CheckProof
.\scripts\Install-Yoga6DevSupervisor.ps1 -Manifest $m.manifest -Sha256 $m.sha256 -Mode DryRun
```

`prepare` and dry-run write only to the isolated sibling `y6dev` directory. Each approved manifest has its own offline proof journal. The scheduled task uses the separate `y6dev/live` journal. Keep that live directory across installations and upgrades. It binds task identities and budgets to the same DEV checkout. Add independently reviewed catalog entries with stable IDs and commits in DEV ancestry. An outstanding claim retains its original manifest. The installer verifies pinned runtime and all reviewed offline repair receipts before activation.

## Native task lifecycle

Run these commands in PowerShell under the intended Yoga6 interactive Windows account. Prepare the manifest in that account and rerun proof for its manifest SHA. The example uses the installed npm x64 Codex binary and the CLI's file auth store. Supply `--codex-auth-store keyring` if the intended account uses Windows Credential Manager.

```powershell
Set-Location -LiteralPath 'C:\Users\User\AppData\Local\BrilliantContentGenerator\runs\microgen-yoga6-work-v3-20261129\supervisor-dev'
$module = 'selenium_pipeline.development_yoga6_dev_supervisor_v1'
$head = 'f8cf2066cfab7edfea9fd33abfccfc82eb9b51b9'
$codex = 'C:\Users\User\AppData\Roaming\npm\node_modules\@openai\codex\node_modules\@openai\codex-win32-x64\vendor\x86_64-pc-windows-msvc\bin\codex.exe'
$m = python -B -E -s -m $module prepare --head $head --codex-exe $codex | ConvertFrom-Json
if ($LASTEXITCODE -ne 0) { throw 'Manifest preparation failed' }
.\scripts\Invoke-Yoga6DevSupervisor.ps1 -Manifest $m.manifest -Sha256 $m.sha256 -Proof
.\scripts\Invoke-Yoga6DevSupervisor.ps1 -Manifest $m.manifest -Sha256 $m.sha256 -Mode CheckProof
python -B -E -s -m $module probe-codex $m.manifest $m.sha256
if ($LASTEXITCODE -ne 0) { throw 'Native ChatGPT authentication probe failed' }
.\scripts\Install-Yoga6DevSupervisor.ps1 -Manifest $m.manifest -Sha256 $m.sha256 -Mode DryRun
.\scripts\Install-Yoga6DevSupervisor.ps1 -Manifest $m.manifest -Sha256 $m.sha256 -Mode Install
.\scripts\Install-Yoga6DevSupervisor.ps1 -Manifest $m.manifest -Sha256 $m.sha256 -Mode Enable
.\scripts\Install-Yoga6DevSupervisor.ps1 -Manifest $m.manifest -Sha256 $m.sha256 -Mode Start
.\scripts\Install-Yoga6DevSupervisor.ps1 -Manifest $m.manifest -Sha256 $m.sha256 -Mode Status
```

`Install` creates only `\MicroGen_AI_Web_Yoga6_DEV_Supervisor_v1` and leaves it disabled. `Enable`, `Start`, `Status`, and `Disable` attest the same owner, action and scope. The task runs at logon and every 30 minutes, starts after missed triggers when available, allows battery operation and has no wake timer. Each live invocation dispatches up to two eligible jobs. On a fresh live journal, the first invocation dispatches the executor and handoff repairs. A second invocation resumes the journal and dispatches the next eligible work. After the first task run reaches Ready with a fresh completion record, repeat `-Mode Start` and read `-Mode Status` after completion. A time trigger may already have started that second invocation.

Verify both runs against Task Scheduler's `LastRunTime` and `LastTaskResult`. Read `y6dev/live/previous-completed.json`, `y6dev/live/last-completed.json`, and `y6dev/native-latest.log` for the manifest SHA, process IDs, dispatches and any reconciled claims. The original worker witnesses and dispositions are in `y6dev/live/a/*/started.json` and `receipt.json`. Verified candidates include `candidate.diff`. A crash before worker start resumes the same claim. A crash after start reconciles the original receipt or quarantines an uncertain outcome. A missing or corrupt journal is held for review. The choice and stop reason persist in `y6dev/live/checkpoint.json`.

For rollback, use `-Mode Disable`. Allow the current bounded invocation to finish, then use `Uninstall-Yoga6DevSupervisor.ps1` with the same manifest. It removes only the disabled task and preserves the checkpoint. A revised manifest can then be installed using fresh proof, with previous live claims and usage limits retained.

DEV receipts are local engineering candidates. Git integration requires independent source review against current GitHub main and the repository's existing exact-head Windows CI gate. Current G2/G3 academic acceptance is unknown until original authenticated evidence is available. Historical G2 29/85 and G3 4/4 possible-Send reservations are preserved as historical observations.
