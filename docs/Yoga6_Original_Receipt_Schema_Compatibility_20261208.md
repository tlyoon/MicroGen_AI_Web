# Pinned historical G2/G3 receipt schema compatibility — 8 December 2026

The original Dell-115 25 November 2026 acceptance receipt has SHA-256 `7c5c24c17be014505b58f88fcc31b716b84e7edf9b41e3b3107a44664b8932e2`. It is source-identity verified and reports **zero academically accepted gates**, one technical-only video-page gate, zero new browser sends and no authorized student publication.

The current `_gate_matrix` introduces three non-academic, zero-valued G3 highlight-worklist counters absent from this older immutable receipt: `new_publisher_quote_mapping_tasks`, `source_only_element_review_worklists` and `source_pinned_rebuild_worklists`. The previous strict comparison rejected the authentic original as a generic evidence mismatch even though its file hash matched the protected pin.

The adapter accepts only the exact historical SHA-256 and only the omission of all three zero-valued counters on the named G3 highlight gate. No gate status, accepted flag, source anchor, worklist nonzero count, publication authority or model-send budget is relaxed. All unrelated receipts still require exact gate equality. The original receipt and protected GitHub pin remain byte-identical.

Adversarial checks: `tests/test_development_pinned_original_receipt_compat_v1.py`. Existing academic-frontier and acceptance-frontier tests must also pass, followed by both exact-head protected Windows CI gates. The fix is not independent G2/G3 acceptance or academic progress and does not reopen any unsafe historical Send.

## Recovery registry capacity migration

The mandatory repair-registration gate exposed an independent root cause: 200 reviewed, append-only recovery rules already occupied the previous hard limit. Do not bypass that contract by relabeling repairs. The registry now validates up to 2,048 rules under a hard 2-MiB source-size limit, while preserving every previous rule's bytes, signature, source-bound handler, required fields and duplicate detection. The sanctioned `Refresh-MicroGenRegistryIntegrityPins.py --sync-reviewed-append` updates the existing acyclic nine-edge SHA pin graph. New bounds are exercised by `tests/test_recovery_registry_capacity_v2.py`, including rejection of a 2,049-entry file and duplicate signatures. This is bounded, audited growth rather than unbounded code execution or automatic scientific authority.
