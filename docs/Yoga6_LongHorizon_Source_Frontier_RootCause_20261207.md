# Why Yoga6 source-code development stalls after every reviewed task batch

**Recorded on 7 December 2026.**

The durable controller was not blocked by GitHub, CI, quota, or the old CRLF conflict at protected main `3a3b03e`. The source-reviewed Codex automatic admission policy was a **finite enumerated test-case catalogue**: 4 reviewed G2/G3 profiles, 2 probes each. Of these 8 possible dynamic tasks, 6 were useful and already integrated through PRs #745-#748, #751 and #752; the remaining two were already covered by prior tests and correctly rejected. Existing Windows regressions even asserted that this condition must produce `HELD_REVIEW`.

This is a *scope replenishment architecture defect*: the project contains more approved G2/G3 requirements than the automatic selector can translate into independently testable tasks. The Zeno governor stores a source-pinned root-cause file, but that artifact is **passive**. It does not authorize or instantiate executable source work, so the scheduler keeps repeating the same hold.

## Corrective architecture in this patch

1. Establish a third, typed reviewed-source frontier in `yoga6_automatic_admission_v1.json`. It supports additional source-grounded G2 two-pass reviewer provenance and G3 highlight/speech timing. The compiler uses only exact, frozen Git source/test SHA-256 pins and reviewed test templates with explicit independent fault-injection witnesses. The new probes demonstrate actual missing coverage in the original suites before they can authorize one bounded Codex source-only test task.
2. An unreviewed or already-covered task does not generate a model call. Existing source reviews, global task claims, no-replay rules, quotas, Windows CI and protected merge remain mandatory.
3. A **genuinely exhausted verified technical-test scope** is now reported explicitly as `VERIFIED_TECHNICAL_SCOPE_EXHAUSTED`, with a typed next dependency. It is not a source-corruption or CI failure, and the scheduler should not classify a clean finite completion as an indefinitely retryable code failure. This does not grant academic acceptance.
4. Keep the append-only recovery rule and all eight native SHA pin dependencies synchronized under the reviewed `Refresh-MicroGenRegistryIntegrityPins.py` utility. Protected CI and guarded native deployment remain prerequisites to declaring the repair installed.

## Boundary: no invented projects

This patch broadens the compiler's reusable source-verified frontier. It does **not** grant unlimited unsupervised source-authoring authority when no evidence-backed tasks remain. Further autonomous source development beyond the newly covered families will require a separate reviewed backlog scout that produces independently testable, non-duplicated engineering tasks from outstanding project goals/approved issues and confirms their CI outcomes. A heartbeat, fake synthetic regression, missing academic evidence, or new unreviewed provider Send must never count as progress. The desired end-to-end long-horizon mechanism is not considered permanently verified until source replenishment, independent review, protected merge, installation and subsequent automatically selected work have all been witnessed.
