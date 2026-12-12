# HP portable Scheduler activation candidate and composition boundary

Task `hp-portable-scheduler-activation-20261212a` starts at protected main
`19b3a7fd7062167db0f398aa7a7009ed0dec03b9`. HP/MAW only. No production
task registration, enrollment, ACL changes, live runtime changes, elevation,
credential access, provider sends, content generation or publication is
authorized in this source-author session. No source commit/push/PR/merge or
extra author is authorized. Old Zenbook M3 task and claim remain unchanged;
its unavailable original candidate must not be reconstructed from summaries.

This independent lane implements the activation state machine and actual
fixed COM effects, with an explicit dependency interface. It does not install
portable owner integration. PR773 was read only at candidate
`be30c485ee35d50330d667408f9f4c9b459f83e3`, tree
`e57abef1e41285bfabccf8ad0ec4ac90700bf224`. Its native module is loaded
lazily by `RetainedWitness`; it is not copied into this branch. The default
`ComScheduler` exposes inventory/preview and rejects all effects. No live
effect guard is provided. The future installed action explicitly holds until
the combined protected guard is reviewed and installed.

## Exact operation and evidence contract

Only `\MicroGen_HP_Portable_EngineeringSupervisor_v1` is permitted. The plan
binds the actual enrolled HP principal SID, native machine/profile/session/
authentication LUID/boot, protected release/tree/manifest/interpreter hashes,
full source file pins, nonce, original inventory/folder ACL and disabled XML.
It expires within ten minutes and within enrollment validity. The action is
the native owner's direct Python312 with `-I -B -S`, the fixed installed
engineering guard, exact ticket and local source working directory. It has
one Exec action, InteractiveToken/LeastPrivilege, no triggers, disabled
create-only registration, IgnoreNew, a 120-second execution bound, no restart,
and no credential. The compiler checks all XML nodes/attributes/defaults;
readback preserves the full definition except the explicitly approved Enabled
transition. Unknown Scheduler serialization holds pending qualification.

`register_disabled`, `enable`, `start`, `stop` each persist an exclusive intent
before requesting `APPROVE HP SCHEDULER <operation> <plan SHA256>` through
native ReadConsoleW/WriteConsoleW. Enrollment readback is never this approval.
No caller JSON, environment SID/host, pipe or author flag supplies it. Decline,
crash, partial write, stderr or lost acknowledgment leaves the original
intent. `recover()` only independently reads/reconciles that original effect;
it never repeats a COM mutation. Absence after an uncertain call is unknown.
The original disabled registration must be verified before enable; start
requires its verified enable; stop targets only the original running instance
and retained live action object. There is no delete, update, upsert, arbitrary
command/path, task-wide process kill or automatic rollback.

The future composition must validate Scheduler folder/task owner and complete
DACL semantics, reject unknown/unreadable/shared-write permissions, retain
source/native ACL locks, and store immutable local journal bytes. This lane's
fixtures do not attest a production DACL. Exact readback includes hidden-task
enumeration and complete XML, ACL, state and instances; collection/access
failure never proves absence. GetFolder root failure `0x80070003` was observed
in the restricted author environment and remains a native inventory hold.
Do not repair Scheduler/WMI/ACL or infer the ordinary-owner result from it.

Start requires an independently read original loaded-source/action receipt,
exact instance, native token/boot and kernel creation/image evidence. The
observer retains SYNCHRONIZE/query-only handles through terminal capture.
Toolhelp parent linkage is queried while that action is live; missing or
ambiguous engine linkage holds. `RetainedWitness` uses PR773 `bind_start` and
`bind_terminal`, so PID absence, reopening a PID, changed handles, boot or token
cannot establish completion. A fast action missed before retention holds.
Scheduler result codes alone never establish start or terminal completion.

## Independently repeatable QA and handover

Use existing Windows Python 3.12 packages. Create an evidence directory outside
every checkout under the authorized runs root, then run:

```powershell
python -B scripts/Verify-PortableSchedulerCandidate.py --repo . --output-root C:\Users\tlyoo\AppData\Local\BrilliantContentGenerator\runs\hp-portable-scheduler-activation-20261212a --fixture-root C:\Users\tlyoo\AppData\Local\BrilliantContentGenerator\runs
```

The runner records exact source hashes, complete candidate patch, raw command
stdout/stderr/exit codes, local review-gate result and a reconstructed candidate
tree using a separate temporary Git index. No source index/ref/commit is
changed. It runs mandatory contract and pin checks plus historical Windows
identity, CIM-failure, native owner/executor/supervisor/postworker regressions.
Native tests query COM and compile in-memory definitions only; all four effect
tests use fixture objects. Real child fixtures establish only their actual
loaded source, action argv, creation/image/session and same retained handle
terminal outcome; they do not establish a Scheduler production start.

The SHA-named session handoff contains the fixed next independent HP QA
command, task and reviewed-dispatch prerequisites. Execute its artifact check:

```powershell
python -B scripts/Verify-PortableSchedulerCandidate.py --repo . --check-handoff <exact SHA-named session-handoff.json> --handoff-sha256 <independently retained SHA256>
```

The check validates every original patch/source/raw-receipt hash and current
candidate bytes, then returns exit 2 with actionable `HELD` prerequisites.
This is deliberate: an artifact is not reviewer acceptance or a live handoff.
Independent HP review must actually accept this exact candidate and run QA
under separate custody. Author reruns never count as independent acceptance.
An authorized dispatcher must separately select/claim a distinct reviewed task
and retain actual worker start/acknowledgment and terminal evidence. Do not
fabricate acceptance, create another author, replay a send or recreate claims.

## PR773 composition and protected source refresh runbook

These are later independently authorized integration stages, not commands to
activate or publish from this session.

1. Preserve this candidate patch/tree/hash/raw receipts and PR773 originals.
   Verify current protected main, both exact PR heads/bases and both required
   Windows CI jobs. A preceding open PR is not an installed API. If main has
   advanced, preserve this lane and safely rebase an isolated current-main
   worktree after PR773's protected merge; no force push or uncertain replay.
2. Review the actual combined API. PR773 LocalEnrollment.context/verify must
   run in the independently installed guard with exact-source checks, held
   native path/ACL locks, current unrestricted ordinary HP owner and protected
   release verification. Read proposal expiry and source binding from its
   original locally sealed custody; add the full protected manifest `files`
   for the scheduler context. Preserve readback-only scope. No raw descriptor
   path, caller `owner` dict or synthetic fixture can implement this port.
3. Implement/review the installed composition port adapter on that combined
   source: locked_context, check_acl, exclusive native-ACL-checked Journal,
   console=console_approval, immutable raw bridge audit, and a live effect_guard verifying the original
   per-operation approval. Retain all source/journal/interpreter path handles
   throughout each effect and fresh recheck. Check complete task/folder SDDL
   owner/DACL/ACE semantics with check_scheduler_sddl/validate_scheduler_acl
   and prospective create inheritance; no ACL repair.
4. Integrate the fixed installed Scheduler action with the trusted bootstrap,
   using `scheduled_readback` before any work. Independently compute actual
   loaded source/manifest, current native token/argv/creation and nonce; publish
   one immutable ACL-locked loaded receipt and wait boundedly for the observer
   to acknowledge retaining the exact kernel object. Wire `RetainedWitness`
   into that observer, not a fresh per-command process that loses its handle.
   A crash requires original accepted terminal evidence or a hold. No arbitrary
   reviewed-dispatch JSON may become an executable command. First one-shot
   remains provider-free engineering readback; worker dispatch needs its own
   reviewed source-bound selector and actual start proof.
5. Regenerate append-only recovery pins on the combined source using
   `Refresh-MicroGenRegistryIntegrityPins.py --sync-reviewed-append`; do not copy
   stale Yoga6 operands. Run `--check`, mandatory universal tests and BOTH
   portable test suites, historical Zenbook compatibility/native identity,
   strict stderr/JSON, registered recovery/pin graph and adversarial tests.
   Independent ordinary-owner HP QA must reproduce native COM inventory and
   memory-only preview, profile/token/boot/ACL/console rejection and retained
   process start/exit. No task is registered by these QA commands.
6. Review source before PR, then obtain both exact-head/current-base Windows CI
   jobs and protected integration of this lane. Verify actual merged tree/files
   and both source merges. Safely stage the combined protected release through
   independently authorized owner source-refresh guards, preserving dirty work
   and original journals. Verify actual HP loaded source; never claim refresh
   from copied source or a saved receipt. Preserve Zenbook behavior and M3 hold.
7. Production installation/enrollment and each exact Scheduler operation remain
   separate genuine local-owner decisions after all these gates. Re-observe
   native HP identity, profile, boot and ACLs; require a fresh source-bound
   machine-local owner readback from a distinct process. Review plan hash and
   original inventory/disabled XML. Never auto-enable from enrollment. Actual
   production mutation is outside this task and cannot be used to test it.
8. Only after protected integration and guarded refresh can an authorized
   controller select a distinct dependency-ready engineering task, atomically
   claim it, actually dispatch and independently verify its start. Record exact
   holds until then. No academic progress or student-publication claim follows.

API basis: [Scheduler schema](https://learn.microsoft.com/en-us/windows/win32/taskschd/task-scheduler-schema),
[create-only registration](https://learn.microsoft.com/en-us/windows/win32/taskschd/taskfolder-registertask),
[hidden-inclusive task enumeration](https://learn.microsoft.com/en-us/windows/win32/taskschd/taskfolder-gettasks),
[instance engine PID](https://learn.microsoft.com/en-us/windows/win32/taskschd/runningtask-enginepid).
