# HP ZCA101 Serway 1–7 — unattended engineering recovery contract

**Purpose:** Keep actual lecture content generation advancing without waiting for a new chat instruction each time a code repair is needed. This supplements the existing, separately scheduled HP content-generation controller. It does not replace or weaken source/scientific/audio/video acceptance gates.

## Invariants
- **Production PC is HP only.** Original textbook PDFs, original figures, claims, narrated lecture files, TTS and MP4 for Chapters 1–7 remain on HP. Code edits occur only in an independent isolated Git worktree on HP.
- **Completion is factual.** Only count verified material when source identity, original figure chain, script/acoustic, MP4 and official completion receipt pass. A successful PR, scheduler tick, deck or reply is not a completed lecture.
- **No replay of uncertain Gemini Sends.** Never discard/overwrite old Send claims, silently resend original requests, or activate paid API fallbacks to recover a failed section.
- **No edited textbooks, altered figures or compromised QA.** All printed source figures must originate from the exact unmodified PDF; require source/figure/pixel validators and protective regression tests.
- **Cost guard:** Codex uses existing authenticated ChatGPT login with API keys removed from its coding subprocess. Maximum **20 bounded Codex engineering sessions per Asia/Kuala_Lumpur calendar day**, as explicitly authorized on 4 December 2026. Preserve the recorded launch counts when increasing the limit (for example, 8 already-used attempts leave 12 authorized attempts). Never reset counters, silently replay an uncertain request, or fall back to paid APIs or local models. This is an internal scheduler allowance, not an increase in the user's external Codex account entitlement; actual usage still depends on the account's real limits.
- **One active repair.** An OS lock, unique worktree and durable pre-launch reservations prevent concurrent or unknown duplicate Codex sessions.
- **Protected code integration:** The agent may change only Python source/tests or documentation in an isolated Git worktree. The supervisor refuses direct production edits, disallowed files, deleted/renamed files, absent regression tests and failing local tests. GitHub required Windows/Linux CI and protected auto-merge cannot be bypassed.
- **Automatic production cutover:** The already-existing HP production controller fetches the latest protected GitHub main and starts verified-generation jobs with the shared production lock; the engineering process never overwrites a running production checkout.

## Executable recovery loop
1. The HP Windows Task Scheduler invokes the new engineering controller from a clean verified main checkout.
2. It reads all 46 original source job records and exact saved failure receipts; select the next source-specific repair with actual scientific evidence: source crop, visual overflow, missing source concept, sparse source, caption, captured provider response or uncertain Send.
3. Reserve a unique repair attempt, prepare an isolated worktree at current main, and launch Codex in workspace-write sandbox to inspect previous attempts, repair one generic mechanism and write source-bound tests.
4. Validate all agent changes with path checks, fault-injection/targeted source-figure and no-replay regressions. Reject unsafe changes and retain the failed candidate without publication or fake completion.
5. Only after local tests pass, push the candidate repair branch and open a protected GitHub PR. Configure CI-gated automatic merge. If Windows/Linux CI fails, launch at most two bounded corrective coding sessions on the same branch; if the PR is behind main, request a protected GitHub update and rerun CI.
6. After a verified merge, existing HP content-generation controller safely updates its clean main checkout and resumes failed subchapters. Repeat for the next outstanding issue; revisit blocked issues on subsequent days with new methods under daily usage limits.
7. Keep explicit machine-readable state, original error receipts and logs. Never misrepresent scheduler ticks, unmerged code, unverified crop images, uncertain model Sends or incomplete video as finished material.

## Operating locations
- Production GitHub checkout: C:\Users\tlyoo\AppData\Local\Microvid\MicroGen_AI_Web_Serway_CH1_7_latest_56b3c82_20261201
- Original Serway sources: G:\My Drive\Serway\Serway_1_7\
- Official campaign checkpoint: G:\My Drive\Serway\Serway_1_7\.microgen_ch17_latest_hp_campaign_20261201\campaign_latest_checkpoint_v1.json
- Engineering durable state: C:\Users\tlyoo\AppData\Local\Microvid\MicroGen_HP_UnattendedEngineering_v1\state.json
- Engineering audit history: same folder, history.jsonl
- Isolated worktrees and Codex/trusted-test logs: same folder, worktrees and logs
- Source/content generation scheduled task: MicroGen_HP_SerwayCh1_7_LongHorizonSourceRecovery_20261203, every 5 min
- Engineering scheduled task: MicroGen_HP_SerwayCh1_7_AutonomousEngineering_20261203, every 15 min

Read-only plan: python -X utf8 -m selenium_pipeline.hp_unattended_engineering_v1 --plan
Run one guarded engineering cycle: python -X utf8 -m selenium_pipeline.hp_unattended_engineering_v1

## Limits, receipts and transparency
This mechanism genuinely launches a bounded coding agent if the installed Codex login, access, connection and quota are available. It cannot guarantee that an arbitrary scientific or provider blocker has a correct automated repair. Unknown provider outcomes, impossible original source crops, lost connectivity, and CI requiring human approval remain visible quarantined failures, not successful completions. No repeated manual prompts should be necessary for the safe classes that its tested coding agent can handle.

The initial deployment must itself pass GitHub's protected Windows/Linux CI and merge to main. The scheduled launcher refuses to run unmerged code. Check the code branch, CI status, durable engineering events and actual verified MP4 receipts when assessing progress.


## Windows coding sandbox access to original source PDFs
The coding agent's Windows workspace-write sandbox may not allow it to open the user's mapped G: drive directly. The supervisor therefore creates a one-use private exhibit folder named .hp_source_evidence_v1 INSIDE the isolated current-main code worktree BEFORE a coding session starts. It includes an exact SHA-verified copy of the original subchapter PDF, at most a few permitted failed-slide artifacts and a sanitized prior error summary. It never copies API tokens or original provider/session claims.

The exhibit folder is explicitly UNVERIFIED debug evidence other than its exact source-PDF bytes; Codex must not modify it. Before any code/test/PR acceptance, the independent supervisor checks the complete file list and every staged exhibit SHA, refuses tampered evidence, deletes the temporary source copy from the coding worktree, and only then scans source/tests changes. No coding agent is granted write access to the user's actual Drive PDF/figure directories. No temporary textbook or candidate PDF may be committed to GitHub.

The helper is version controlled as selenium_pipeline/hp_engineering_source_evidence_v1.py and has independent mutation/no-copy/no-token regression tests. This protects source fidelity while enabling actual offline debugging of previously blocked sections such as 5.7.


## 2026-12-04 — 20 daily Codex sessions (authoritative development contract amendment)
At the user's explicit instruction, the installed HP unattended engineering controller is authorized for **up to 20 Codex engineering launches per Malaysia calendar day**, replacing the previous internal limit of 8. The source of truth is the version-controlled constant MAX_CODEX_SESSIONS_PER_DAY=20 in selenium_pipeline/hp_unattended_engineering_v1.py, together with the persisted state.json launches ledger. This is a local *scheduler allowance*, not a change to any external Codex/OpenAI account quota, service availability, or paid API plan. Do not enable paid Gemini/API fallbacks to substitute for missing Codex capacity.

Preserve the old session counts and durable reservation tokens across code upgrades and restarts: for example, when 8 sessions have already been used on 4 December, exactly 12 more may start on that same Malaysian date. A session is reserved and charged against the local quota before calling Codex, and an unknown outcome cannot be replayed. Enforce a strict maximum of 20, never reset the launch ledger just to obtain more sessions, and continue automatically on subsequent days with a fresh allowance, subject to account availability and safety gates. Keep protected GitHub CI, original source/figure fidelity, no-repeat Gemini provider claims, source-pinned local evidence, and independently verified MP4/TTS QA mandatory.

Daily accounting and per-issue attempt limits must consistently use Asia/Kuala_Lumpur (UTC+08:00). Historical attempt times are recorded as UTC ISO 8601; convert them to MYT before comparing calendar days. Select an as-yet-unattempted source/figure/curriculum issue before repeating an unresolved provider claim solely because main changed. Keep at most three unattended development attempts for the same subchapter in a Malaysian day (including previously merged but unsuccessful scientific fixes). Reserve remaining quota for different actionable blockers, especially genuine textbook source-figure extraction failures, rather than repeatedly modifying Section 7.4 without academic progress. The native HP 15-minute engineering scheduler and existing five-minute lecture-generation tasks must stay enabled.

**Exit criteria:** Show actual new verified lectures progressing beyond 29/46 and verified repair PRs, rather than interpreting scheduled runs or consumed coding sessions as academic advancement.
