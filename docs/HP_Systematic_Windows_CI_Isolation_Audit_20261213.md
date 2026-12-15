# HP systematic Windows CI isolation audit

Author task: `hp-systematic-windows-ci-isolation-audit-20261213a`.
Base: `39464e71e9b9cd4ed76e46b9a0f39d580d42002d`.
Prior PR774 source: `f30dea3e4f72983125f1528fdc8d6ef43ceb179064438cf0580c17157b083ed0`.
Prior patch: `6605d5b1e41b43b2bfa898094d7702a0725473309d7b696592e24031d697ffe5`.

This is a bounded source/test milestone independent of live L2. Author results,
hosted CI, independent review, protected integration and owner activation are
separate evidence. No runtime, Scheduler, ACL, credential or owner change is
part of this repair. The three-layer owner directive is applicable but remains
pending protected executable adoption; this audit does not claim that adoption.

## Method and original failures

The initial inventory parsed and SHA-256-hashed every Python file in `tests/`
and `selenium_pipeline/tests/`: 319 files, 51,274 lines. Every file received
ambient-risk classification; matching lines, imports and module-level calls are
retained in an external immutable inventory. Inventory is static screening,
not a claim that every branch was dynamically exercised.

CI run 49057165191, job 150899939515, stopped with 772 passed, 42 skipped,
one failure and six subtests. A scratch-marker test reached `QA_HP_WINDOWS_ONLY`
before its intended `QA_SCRATCH_INSIDE_EXISTING_RUN` rejection. On the unchanged
exact prior source, controlled non-HP observations reproduced all three marker
failures and four further native COM fixture failures at
`HP_LAYOUT_MACHINE_REQUIRED`: seven failures, no skips. Raw original evidence
and source bindings remain external; a reproduction is not hosted execution.

The earlier clean-directory and ambient-psutil repairs, their tests, and the
prior twelve appended registry entries are preserved. The executable rule
`HP_HOSTED_WINDOWS_FIXTURE_OBSERVATION_20261213` selects a handler in `tests/`
only. The loader merely identifies it; production never imports this handler.

## Coverage and disposition

| Ambient assumption | Initial files flagged | Review and deterministic coverage |
| --- | ---: | --- |
| Machine, token, SID | 19 | Explicit scoped fixture HP observation; actual non-HP guard rejection before source/owner/claim; real token-validator ordinary/elevated/restricted/AppContainer/session/primary/integrity cases. No machine rename. |
| Installed packages | 20 | Retained real absent and ambient-present/cached psutil import faults. Fixture interpreter identity remains local; independent production interpreter, runtime, metadata, native bytes and wheel pins remain exact. |
| Filesystem, drives, roots | 212 | No installed application parent dependency. Existing clean-root reproduction preserved; present/absent/empty LOCALAPPDATA tests. Real scratch checkout/ancestor/run-marker, junction, reuse, state-overlap and short-path checks preserved. |
| Boot and interpreter | 40 | Real retained handles, kernel object comparison, raw Windows boot/timer probes and actual exit evidence retained. The bias fixture has scoped HP observation; genuine physical-HP volume-root and host-restricted tests keep their existing scope. |
| Environment and cwd | 73 | Native runs from a different cwd with hostile/absent GIT_DIR, PYTHONPATH, PYTEST_ADDOPTS and PIP_INDEX_URL. Child environment is independently inspected. Absolute source/test operands and Git-discovery sanitization retained. |
| Time | 26 | Synthetic policy clocks and injected sample faults reviewed; real monotonic bracketing retained. COM fixture creates fresh deadlines and never edits the clock. Timing checks remain assertions. |
| Privilege, DPAPI, ACL | 52 | COM identity observations are injected only after all live COM objects are replaced. Real PowerShell guards reject elevated/session-zero/wrong-SID/wrong-profile/non-HP observations with zero fixture effect. DPAPI/custody tests use fixtures; genuine console and ACL query checks remain. |
| Network | 49 | Provider, GitHub and browser test ports are mocked or loopback fixtures; native source guards remain authoritative. The initial author process denylist failed on Windows; the incident and replacement guard are detailed below. No model send is evidenced. |
| Processes | 76 | New and adjacent native fixture launches explicitly use CREATE_NO_WINDOW. Actual kernel handles, start, stdout/stderr, timeout and terminal tests remain. Existing unrelated launch paths are recorded by the inventory. |
| Skips and optional tools | 51 | No new skip/xfail or assertion removal. Existing host/tool-specific tests retain their conditions. Subsequent author tests block prohibited Codex/PDFLaTeX creation before Popen and report failures; original genuine tests remain. |

All `run_qa` callers were reviewed: normal CLI/supervisor, native owner,
preinstall bootstrap and author verifiers. `_guarded_run_qa` checks machine,
role, contract/current source and state/scratch layout before native owner/locks,
claim, reservation or child. `_run_job` repeats layout/source checks before
reservation. `execute(independent=True)` requires a real ordinary owner and HP
before writing process intent. Rejection may write only the public API's
explicit durable HELD diagnostic to the separately validated state root.

Tests using `_run_job` are author fixtures; their adapters force native
`independent=False`. A synthetic ordinary-token fixture stops at an explicit
claim barrier. It cannot create a live claim, install, approve or launch through
the production admission route. The real PowerShell identity query is retained
separately from fixture observations; its bytes do not become fixture approval.

Further source-bound reproductions found three adjacent problems:

- State overlap was checked inside the worker after the independent claim;
  the queue could journal inside source before rejection. Two red tests proved
  these paths without remote claims. A further red test reached queue dispatch
  for an invalid nested scratch operand. A shared read-only disjoint-state
  preflight and validation of every queued state/scratch now precede claims or
  queue persistence. Same, ancestor, descendant and existing-run faults are
  tested with unreachable owner/claim/worker sentinels.
- Three catalog-pin assignments in the autonomous-loop test module survived
  teardown. An ordered reproduction passed its first test and failed its
  restoration test. All three now use pytest monkeypatch scope; normal and
  exceptional teardown restore the original production module pin. Seven
  module-attribute assignment sites were screened: the other four were already
  scoped or confined to separate child interpreters.
- Synthetic Git source used Windows default CRLF writes and depended on ambient
  autocrlf configuration. Real `git diff --check` identified the CR byte as
  trailing whitespace in an original failed fixture. The two integrator fixture
  modules now write explicit LF. False, true and absent ambient autocrlf tests
  retain a real trailing-whitespace rejection. No production whitespace check
  or Git configuration is relaxed. Historical CRLF source-reconciliation rules
  were reviewed first; their clean-protected-source authority remains unchanged.

These use `HP_QA_STATE_SCOPE_PREFLIGHT_20261213`,
`HP_SCOPED_TEST_CATALOG_PIN_20261213` and
`HP_EXPLICIT_LF_GIT_FIXTURE_20261213`. Test recoveries remain in tests. The
existing single change-review manifest lists all additions; the registry and
integrator/native consumer pins must be synchronized together.

## Author scope incident

The first full author attempt used a subprocess audit hook that checked the
Windows `executable` event argument. That argument was `None`, so the denylist
failed. Three prohibited native Codex CLI probes and two prohibited PDFLaTeX
launches actually occurred. This violated the explicit author limits and was
disclosed during the session; the full original streams remain external.

One CLI probe failed its version gate; two failed bundled-model-catalog gates,
before auth/server/exec/model-send stages in the sequential source. No new model
send is evidenced. Both PDFLaTeX processes failed fresh MiKTeX setup with access
denied; no successful compilation is evidenced, and no PDF exists in the
retained legacy fixture directory. Do not infer restoration of external state
or a successful output from those failures. The other test cleaned its own
TemporaryDirectory on exit.

`HP_AUTHOR_PRE_POPEN_SCOPE_20261213` registers a test-only command check before
`Popen.__init__` reaches native creation. It checks actual list/string argv,
`executable=None` and explicit overrides, cmd wrappers and Node entrypoints;
all children receive CREATE_NO_WINDOW. Nine adversarial command forms were
proved unable to reach a mocked Windows CreateProcess, without retrying a
prohibited executable. A harmless real Python child verifies the hidden flag.
The external author runner now uses this handler; blocked genuine tests are
reported as failures. This is an author-harness safeguard, not a production
launcher, owner grant, independent approval or general sandbox certification.
The immutable external incident SHA is
`c1fd6d5427af9ed57d97b901058277758d9cb72fa6f23de95ccb8a6f6c207f2a`.

## Validation and remaining uncertainty

External source-bound author receipts contain exact commands, source/patch
hashes, test counts, failures, skips, raw streams and bounded terminal outcomes.
They include focused HP/controlled-non-HP tests, the prior nineteen modules plus
the new isolation module and three adjacent modules, contract/repair checks, all twelve dependency pins,
and an attempted complete `tests selenium_pipeline/tests` run with no maxfail
truncation. Missing offline dependencies and user-prohibited native operations
remain explicit gaps. No public downloads or global installation are allowed.

The first complete attempt on intermediate source
`2e52eca825839682e1d60e54c62eb31a7514fc885f2d7533d3abfabc4cc9c5d5`
finished in 32 minutes: 3,083 passed, 91 failed, 56 errors, 113 skipped and
50 subtests. It is failed author evidence, including the scope incident, not
acceptance. Before the later fixes the prior nineteen modules plus isolation
had 569 passed, one existing DPAPI skip and 16 subtests; the first repaired
guard subset had 47 passed without skips. Final-source results belong in the
external frozen handoff so these intermediate results cannot be reused.

Unresolved local conditions include denied G: source stat access (including
collection), missing jsonschema, python-docx available only in the user site
excluded by isolated Python, and native PowerShell -File execution policy.
Neither permissions nor execution policy is changed. Ordinary child imports
may also lack the parent-only offline target. One daemon CIM ownership test
failed under the restricted author token and requires original diagnostics.
The local media/SDK package versions differ from the original hosted image:
PyMuPDF 1.28.2 versus 2.2, pypdf 6.19 versus 7.3.1, Pillow 12.3 versus 13.0,
imageio-ffmpeg 0.6 versus 0.8.2 and google-genai 2.28 versus 2.34. The original
seven runtime pins and eighteen wheels remain unchanged. The broad workflow
uses floating dependencies beyond pytest; no local fixture pass proves their
next hosted versions.

The CI workflow retains both required Windows jobs, pytest 9.2.0, existing
timeouts and branch protections. Its historical maxfail setting is unchanged;
the author broad attempt does not truncate at the first failure. New hosted
execution is still required: fixture emulation cannot establish hosted token,
Windows-image, package-version or optional-tool behavior.

The controller must verify the frozen candidate and new distinct request
`hp-systematic-windows-ci-independent-20261213a`, perform genuine independent
Windows QA/review, safely fast-forward PR774, obtain fresh exact-head/current-base
CI and legitimate independent review, and use protected merge and guarded
deployment. Existing source, old QA results, lost handles and worktrees must
remain intact. Deployment, 900-second recurrence and a distinct authorized
successor start require their own original evidence.

## Resumed source milestone, 14 December 2026

The same author task/session resumed from the controller's definite quota exit
1. Exact resumed source was
`14de6b0ba6aebfc0df2fde4b78c8426f4ccc3c014f081cf9de22de60ee2d5651`,
patch `7040633e37989041c7de404ca8f8aedf8fe324addbcb66faed178e6a07118f34`.
Original contracts were reread through the previously verified exact mirror.
Actual full-read provenance is external SHA
`2cb88471037e9bad70537f9aba3fd1eaf66f3a466f457ed3d481368fc7da8d00`.
Updated START_HERE SHA is
`77a6f1253e7a9cfd63a84327eb3da9f9473e4db454d2ca0da0b3c9f5ae024afd`;
fourth-principle contract SHA is
`5f8cbb76541667012d809732c62910c735e2f1b0de9622c206b7ead10d05948c`;
its policy SHA is
`62c53f3e1acd37a8e5ade50476fbd932e21540997ce573267a071dc07d5141be`.
Shared seq9 handoff is
`99b647ef53019a4647c216c62a7fbc535aa6b6d6e96eaca792708a76ef41b02e`.
Its branch and the retained local checkpoint branch are both referenced in the
resumed handoff. Neither replaces the other based on timestamps.

The prior23 analysis
`1aba3910661f9aacffbdc464a04f4b386b738978e669eb8b98dd2c8026b3420e`
contains 700 passed, 12 failed, one existing skip and 16 subtests on source
`810d089c8b9d08d694903fbdb4e5339e5406fae8fd234c7f6d39c1b465273c17`.
Its three entrypoint fixtures omitted complete reviewed request operands;
these now carry explicit fixture source observations and full requests. They
retain durable holds and never claim an independent or protected integration.

Seven retained red reproductions exposed later guard ordering: invalid task,
expected/actual source, test selector, interpreter/runtime and non-HP queue.
The shared reviewed-input preflight now rejects the six reviewed-input/runtime
faults before owner/claim/launch; the actual HP guard precedes queue mutation.
Adversarial sentinels prove those boundaries. `run_qa` repeats the source and
runtime checks in the child. No production identity check was weakened.

Nine native PowerShell fixtures failed before their assertions because -File
execution was denied. Their retained bodies use only fixed fake integration,
author and Git ports. A short fixed native command verifies the exact fixture
SHA again, then executes that body with its original path context. Large
fixtures exceed Windows argv limits if copied into an encoded command. Native
PowerShell parsing, budget accounting, refusal, reservation and uncertain
restart assertions remain real. No ExecutionPolicy flag, policy change or
skip was introduced. Path/hash, actual native denial, loader/byte drift,
nested-command and quoted-regex screening tests cover the helper. Other native
permission failures remain genuine holds; notably the original CIM diagnostic
returned ACCESS_DENIED while a native process query worked. The daemon guard
has no new fallback on a denied ownership query.

The author harness checks actual argv before Popen and again at native
CreateProcess, including nested PowerShell command/file/encoded operands and
Python command operands in the selected fixtures. A lexer avoids treating
quoted regex pipes as commands. Direct malicious operands and changed fixture
loaders stop before mocked native creation. Native quota tests replace Popen
and DLL APIs before adapter entry. This proves the reviewed selected paths;
arbitrary descendant programs are not sandboxed by a Python hook. Therefore
the complete newest-source suite is HELD rather than launched without proof.
The failed original complete attempt remains unchanged evidence. New final
selected/contract/pin counts and raw hashes are external in the frozen handoff.

## Quota stall recovery and remaining native boundary

Historical quota backoff and refusal latches were reviewed and preserved.
`development_codex_quota_recovery_v1` adds a typed read-only budget observer and
one same-task/session recovery under explicit reviewed authority. The
[official app-server protocol](https://developers.openai.com/codex/app-server/)
documents stdio JSONL, initialization and `account/rateLimits/read`. This
adapter sends only those initialization/read messages, never a thread, turn,
model probe, login, credit reset or billing request. It accepts only a pinned
approved direct executable, runs headlessly in a one-process kill-on-close
job, and bounds time, messages and bytes. Receipt fields exclude account IDs,
credit balances and secrets. Unsupported/missing windows, inconsistent views,
unknown spend controls and expired observations fail closed. Elapsed reset
time or paid/reset credits cannot authorize a send.

The resume path reconciles exact original session/task/claim, definite quota
terminal, worktree snapshot, policies, active process and expiring authority.
It writes one durable same-session intent before the reviewed native launch
port, checks exact direct executable argv, and verifies original start/terminal
readback. An uncertain launch cannot be retried; a resumed terminal cannot
start a second resume. It never creates a new claim. Tests include malformed
and missing RPCs, exhausted/returned allowance, active/unknown worker, source/
policy/claim/session drift, missing/expired authority, uncertain launch/start,
terminal readback and restart. All stdio and resume effects are mocks; the
resumed author performed zero actual Codex/provider probes or PDFLaTeX launches.

`BoundedLauncher.recover_quota` is a separate explicit recovery entry. It is
not a conditional tick REPAIR effect, whose zero-model requirement is intact.
Existing native ports remain unprovisioned and return HELD. Controller review,
protected integration and independent enrollment of exact native evidence/
stdio/resume ports remain necessary before runtime use. Actual installed CLI
schema, entitlement and process custody have not been validated by this author.

The machine-independence amendment is approved but pending compatible source
adoption. `MAW_MACHINE_INDEPENDENT_CORE_AND_CAPABILITY_ADAPTERS` is the mandatory
distinct next milestone after this audit, not a circular prerequisite for
this source repair. Other PCs and live automation remain outside this task.
