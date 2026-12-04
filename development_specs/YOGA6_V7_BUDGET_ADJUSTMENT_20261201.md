# Yoga6 V7 model-authoring budget adjustment (1 December 2026)

The physical host-controlled development continuation limit was 2 launches per day and 4 launches lifetime. These conservative pilot bounds were not provider usage limits. They halted development after two valid automatic authoring sessions, despite successful recovery and regression evidence.

User requested adjustment so this artificial constraint does not obstruct long-horizon progress. The host controller now permits up to **8 launches per Malaysia local day and 64 lifetime**. These remain finite anti-runaway limits, not guarantees of provider capacity.

The existing two model-launch reservations and provider errors are preserved without replay. Daily launch counts are not reset by this adjustment, and independent source-fingerprint checks, real Windows regression checks, branch isolation, process mutex, and exact signed one-Send safety gates remain in place. Unknown model failures and genuine provider cybersecurity refusals continue to hard-stop.

The offline V7 signed model-history reader now accepts *new* attestations with up to 8 reservations per UTC day and 64 lifetime. It continues to enforce the *original* budget and model identity for any already-accepted signed model history. An old signed 4/2 history is NOT silently upgraded. The offline V7 Python controller still authorizes zero provider calls; the actual Codex authoring occurs through the separate host owner launcher.

This adjustment does not change OpenAI's usage limits, does not invoke paid Gemini API generation, does not change academic G2/G3 acceptance, and does not authorize GitHub main merges or student release. Exhaustion and provider quota remain distinct hold reasons.

Evidence: host test and pinned receipt SHA-256 in the corresponding Google Drive handoff.