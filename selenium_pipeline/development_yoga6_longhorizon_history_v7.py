"""Bounded read-only discovery and owner-attested historical frontier intake."""

from __future__ import annotations

import os
from pathlib import Path
import re
import stat
import subprocess

from . import development_academic_handoff_v6 as v6
from .development_session_bootstrap_v2 import GitHubDiscoveryUnavailable
from .recovery_registry import lookup_mechanism

COMPONENTS = ("staged_work", "manifest", "one_send_ledger", "saved_reply",
              "independent_test", "git_base", "scheduler_receipt")
ORIGINALS_REQUIRED = "ORIGINAL_STAGED_WORK_REQUIRED"
APPROVAL_CHANGED = "HISTORICAL_APPROVAL_CHANGED"
HISTORY_SCOPE = "OWNER_ATTESTED_READ_ONLY_HISTORICAL_EXPORT"
RUNTIME = Path("C:/Users/User/AppData/Local/Microvid/MicroGen_AI_Web_Work_v3")
CHECKPOINTS = Path("C:/Users/User/AppData/Local/MicroGen_AI_Web_Checkpoints")
G3_ARCHIVED_REPLY = Path("tests/fixtures/g3_highlight_speech_timing_original_ui_python_v1.txt")
G3_REPLY_SHA = "85b95c9367576609b35a9ac1c0f795331b7dd7be0606bc0adc90ddf8bb5657be"
SOURCE_NAMES = {
    v6.WORK_DIRECTORY: "staged_work",
    "inbox": "manifest",
    "state": "one_send_ledger_or_v71_state",
    "ACCEPTANCE_COMPLETION_SCHEDULER_V1": "scheduler_receipt",
    "LONG_HORIZON_CODE_AUTHOR_V1_20261126": "original_coding_backlog",
    "AUTONOMOUS_CODE_PROMOTION_V1_20261127": "original_control_root",
    "MICROGEN_AUTONOMOUS_CODE_WORKTREES_V1": "original_git_base",
    "historical-originals": "owner_export",
}


def _directory(path):
    try:
        mode = path.lstat().st_mode
        if v6.redirected(path):
            return {"status": "REDIRECTED"}
        if not stat.S_ISDIR(mode):
            return {"status": "WRONG_TYPE"}
        matches = {}
        count = 0
        with os.scandir(path) as stream:
            for index, entry in enumerate(stream, 1):
                if index > 128:
                    return {"status": "SEARCH_LIMIT", "entries_read": index - 1, "matches": matches}
                count = index
                if entry.name in SOURCE_NAMES:
                    matches[entry.name] = SOURCE_NAMES[entry.name]
        return {"status": "SEARCHED", "entries_read": count, "matches": matches}
    except FileNotFoundError:
        return {"status": "ABSENT"}
    except OSError as exc:
        return {"status": "READ_FAILED", "error": type(exc).__name__}


def coverage(checkout):
    """Index metadata from the named technical handoffs, leaving production journals closed."""
    parent = checkout.repo.parent
    paths = (
        checkout.repo / ".work_handoff_v7",
        parent / "state",
        parent / "yoga6-v6-proof-181920839" / "original-evidence-check",
        parent / "yoga6-v6-proof-181920839" / "original-evidence-final",
        RUNTIME / "LongHorizonV7_20261201",
        RUNTIME / "OutcomeHandoffV6_20261130",
        RUNTIME / "QueueReplenishmentV4_20261130",
        RUNTIME / "PersistentSupervisorDev_20261129",
        CHECKPOINTS,
    )
    indexed = [{"directory": str(path), **_directory(path)} for path in paths]
    archived = v6._git_bound_sha(checkout.repo, checkout.head, G3_ARCHIVED_REPLY.as_posix(), v6.MAX_REPLY)
    return {"method": "DIRECT_CHILD_METADATA_LIMIT_128_PER_NAMED_TECHNICAL_ROOT",
            "roots": indexed, "fixture_subtrees_excluded": True, "production_journals_opened": 0,
            "tracked_historical_reply": {"path": G3_ARCHIVED_REPLY.as_posix(), "sha256": archived,
                                         "matches_known_original": archived == G3_REPLY_SHA},
            "historical_inputs_without_attested_pairing": list(COMPONENTS)}


def checkpoint_coverage(observation):
    """Record changes in evidence coverage independently of unrelated file counts."""
    if "roots" not in observation:
        return observation
    v6.require(lookup_mechanism("yoga6_dev_code_supervisor", "V7_IDLE_HOST_INVENTORY_CHURN")
               == "RECORD_HISTORICAL_COVERAGE_WITHOUT_DIAGNOSTIC_FILE_COUNTS",
               "Missing registered V7 idle inventory recovery")
    return {**observation, "roots": [
        {key: value for key, value in root.items() if key != "entries_read"}
        for root in observation["roots"]
    ]}


def hold(code=ORIGINALS_REQUIRED, reason=None):
    return {"code": code, "reason": reason or
            "No complete owner-attested pairing of original staged work, one-Send and saved evidence",
            "missing_capability": HISTORY_SCOPE,
            "next_allowed_action": "Provide an owner-attested original frontier export with exact pins"}


def attest_approval(spec, previous):
    if spec is None and previous is None:
        return
    v6.require(lookup_mechanism("yoga6_dev_code_supervisor", "V7_LATE_OWNER_EVIDENCE")
               == "RECONCILE_OWNER_EVIDENCE_WITHOUT_REINITIALIZING_CLAIMS",
               "Missing registered V7 owner evidence admission")
    if previous is not None and (spec is None or spec["roots"] != previous["roots"] or any(
        spec["pins"].get(ident) != pins for ident, pins in previous["pins"].items()
    )):
        raise v6.Hold(APPROVAL_CHANGED, "Original owner-approved historical roots or pins changed",
                      "Restore the original pins and append any newly approved historical inputs")


def prepare(spec, checkout, state):
    """Build dynamically keyed candidates from reviewed owner pins and the V6 reader."""
    if spec is None:
        return [], {}, hold()
    v6.require(type(spec) is dict and set(spec) == {"scope", "roots", "pins"}
               and spec["scope"] == HISTORY_SCOPE
               and set(spec["roots"]) == {"control", "backlog", "acceptance", "originals"}
               and type(spec["pins"]) is dict and len(spec["pins"]) <= 12,
               "Historical handoff requires finite explicit original owner pins")
    frontier = v6.Frontier(**{key: Path(path) for key, path in spec["roots"].items()})
    roots = (*frontier.roots(), checkout.repo, state)
    for index, root in enumerate(roots):
        v6.require(root.is_absolute() and root.resolve() == root and not v6.redirected(root)
                   and all(not (root.is_relative_to(other) or other.is_relative_to(root))
                           for other in roots[:index]), "Historical evidence and execution must be isolated")
        if index < 4:
            v6.require(not (root.is_relative_to(CHECKPOINTS) or CHECKPOINTS.is_relative_to(root))
                       and root.is_dir(),
                       "Historical intake requires a separate read-only owner export")
    files = {p.stem: p for p in frontier.candidates()}
    entries, holds = [], {}
    pin_fields = set(COMPONENTS) | {"frontier_head"}
    for ident, pins in sorted(spec["pins"].items()):
        if ident not in files:
            holds[ident] = hold(reason="Original staged work JSON is missing")
            continue
        try:
            v6.require(v6.JOB_ID.fullmatch(ident) and type(pins) is dict
                       and pin_fields <= set(pins) <= pin_fields | {"exported_repo"}
                       and all(isinstance(pins[k], str) and v6.HEX.fullmatch(pins[k])
                               for k in COMPONENTS if k != "git_base")
                       and all(re.fullmatch(r"[a-f0-9]{40}", pins[key])
                               for key in ("git_base", "frontier_head")),
                       "Malformed original SHA or job in owner handoff")
            entries.append((ident, frontier, files[ident], pins, admit(frontier, files[ident], pins, checkout)))
        except GitHubDiscoveryUnavailable:
            raise
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
            code = exc.code if isinstance(exc, v6.Hold) else "ORIGINAL_EVIDENCE_UNVERIFIED"
            holds[ident] = hold(code, str(exc))
    for ident in files.keys() - spec["pins"].keys():
        holds[ident] = hold("ORIGINAL_OWNER_PINS_REQUIRED", "Staged file has no authenticated original pins")
    return entries, holds, None if files else hold()


def admit(frontier, path, pins, checkout):
    work, work_sha = v6.read_json(v6._under(frontier.control, path))
    for key, observed in {
        "staged_work": work_sha,
        "manifest": work.get("source_job_manifest_sha256"),
        "saved_reply": work.get("original_reply_sha256"),
        "independent_test": work.get("independent_test_sha256"),
        "scheduler_receipt": work.get("academic_receipt_sha256"),
    }.items():
        v6.require(pins[key] == observed, f"Owner-attested original {key} SHA changed")
    ledger = frontier.backlog / "state" / path.stem / "coding_state.json"
    _, ledger_sha = v6.read_json(v6._under(frontier.backlog, ledger))
    v6.require(pins["one_send_ledger"] == ledger_sha, "Original one-Send ledger SHA changed")
    exported_repo = None
    if "exported_repo" in pins:
        name = pins["exported_repo"]
        v6.require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,95}", name),
                   "Original Git export must be a named child of the owner source root")
        exported_repo = v6._under(frontier.originals, frontier.originals / name)
    admission = v6.admit(frontier=frontier, work_file=path, checkout=checkout,
                         original_frontier_head=pins["frontier_head"], historical_export=exported_repo)
    v6.require(admission["original_base_sha"] == pins["git_base"]
               and admission["reservation_sha256"] == ledger_sha
               and admission["work_sha256"] == work_sha, "Original staged item, ledger or Git base changed")
    return admission
