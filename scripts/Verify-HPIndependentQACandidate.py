"""Freeze exact HP source/patch and emit independent QA handover; optionally test as author.

Emitting an independent request does not authorize or witness an owner dispatch.
No commits, provider calls, public downloads, Scheduler or ACL changes here.
"""
import argparse
import json
from pathlib import Path
import sys
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from selenium_pipeline import development_hp_independent_qa_v1 as qa
from selenium_pipeline.development_hp_qa_process_v1 import encode, regular, sha, write_once


TESTS = [
    "tests/test_development_hp_independent_qa_v1.py",
    "tests/test_narration_saved_recovery.py",
    "tests/test_rfh_narration_transport.py",
    "tests/test_ch14_targeted_recovery_v1.py",
    "tests/test_hp_saved_narration_no_replay_20261203.py",
    "tests/test_source_caption_figure_chain_v1.py",
    "tests/test_development_zeno_governor_v1.py",
    "tests/test_development_zeno_live_code_v1.py",
    "tests/test_recovery_registry_capacity_v2.py",
    "tests/test_registry_pin_dependency_graph.py",
    "tests/test_recovery_integrity_baseline_20261201.py",
    "tests/test_development_five_gates_v1.py",
    "tests/test_gemini_hidden_send_guard.py",
    "tests/test_gemini_response_recovery.py",
    "tests/test_paid_api_selenium_only_gate.py",
    "tests/test_standing_gemini38_flash_ttsqa_20261127.py",
    "tests/test_universal_development_contract_v1.py",
]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument("--state-root", type=Path, required=True)
    parser.add_argument("--scratch-parent", type=Path, required=True)
    parser.add_argument("--wheelhouse", type=Path, required=True)
    parser.add_argument("--existing-author-target", type=Path)
    parser.add_argument("--run-author", action="store_true")
    args = parser.parse_args()
    repo, root = regular(args.repo.absolute(), directory=True), regular(args.state_root.absolute(), directory=True)
    require = qa.require
    require(root != repo and repo not in root.parents and root not in repo.parents, "QA_HANDOVER_OUTSIDE_SOURCE_REQUIRED")
    binding, patch = qa.source_binding(repo)
    source_raw = encode(binding)
    digest = sha(source_raw)
    for name, raw in ((digest + ".source.json", source_raw), (sha(patch) + ".candidate.patch", patch)):
        path = root / name
        if not path.exists():
            write_once(path, raw)
        require(regular(path).read_bytes() == raw, "QA_HANDOVER_BYTES_CHANGED")
    request = {"state_root": str(root), "scratch_parent": str(args.scratch_parent.absolute()),
               "task": "hp-independent-qa-preflight-recovery-20261212a", "tests": TESTS,
               "expected_source_sha256": digest, "independent": True, "target": None,
               "wheelhouse": str(args.wheelhouse.absolute()), "allow_public": False, "base": binding["head"]}
    raw = encode(request)
    request_path = root / (sha(raw) + ".independent-request.json")
    if not request_path.exists():
        write_once(request_path, raw)
    result = {"status": "INDEPENDENT_REQUEST_STAGED_NOT_DISPATCHED", "source_sha256": digest,
              "patch_sha256": sha(patch), "request": str(request_path), "request_sha256": sha(raw),
              "independent_start_verified": False, "protected_merge": False, "owner_refreshed": False}
    if args.run_author:
        author = {**request, "independent": False, "target": args.existing_author_target,
                  "task": "hp-qa-author-" + uuid.uuid4().hex[:12]}
        result["author_result"] = qa.run_qa(repo=repo, **author)
    body = encode(result)
    write_once(root / (sha(body) + ".handover.json"), body)
    print(json.dumps(result, sort_keys=True))
    return 0 if "author_result" not in result or result["author_result"]["status"] == "PASSED" else 2


if __name__ == "__main__":
    raise SystemExit(main())
