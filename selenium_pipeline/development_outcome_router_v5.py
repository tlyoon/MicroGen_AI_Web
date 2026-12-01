"""Provider-free G2 source-QA routing prototype for an isolated workspace.

The trusted caller supplies exact file pins and a checkout observer. A consensus
pin must come from the independent saved-review validator's owner. The router
consumes that result and performs local PDF evidence checks.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict, dataclass
import hashlib
import json
from pathlib import Path
import re

from .development_continuity_executor_v71 import _atomic_json, _exclusive
from .figure_source_identity import _sha, require
from .pdf_text_source_span_witness import prove_source_quote_occurrence


CONSENSUS_STATUS = "INDEPENDENTLY_REVALIDATED_AI_SOURCE_MATH_AGREEMENT_QUEUE"
CONSENSUS_VERIFIER = "ai_academic_review_consensus.reconcile_actual_review_queue"
QUOTE_STATUS = "PHYSICALLY_WITNESSED_SOURCE_CITATIONS_V1"
SOURCE_FILES = {"source.pdf": "source", "slides.pdf": "slides", "script.txt": "script"}
MAX_EVENT_BYTES = 2_000_000
MAX_ORIGINAL_UNITS = 10_000


@dataclass(frozen=True)
class FilePin:
    path: Path
    sha256: str


@dataclass(frozen=True)
class SourceEvent:
    """The consensus pin covers the verifier result and its original input identity."""

    head: str
    original_folder: Path
    queue: FilePin
    independent_consensus: FilePin
    quote_candidates: FilePin | None = None


@dataclass(frozen=True)
class SourceQuoteTask:
    fingerprint: str
    unit: str
    target_artifact: str
    head: str
    original_scope: str
    source_sha256: str
    queue_evidence_sha256: str
    quote_evidence_sha256: str
    depends_on_consensus_sha256: str
    source_page: int
    quote_sha256: str
    blocker: str
    kind: str = "SOURCE_ONLY_QA"
    failing_condition: str = "Unresolved original unit lacks a verified router quote handoff"
    capability: str = "READ_LOCAL_PDF_AND_RECORD_WITNESS"
    authorization: str = "ISOLATED_SOURCE_QA"
    paid_cost: int = 0
    successor: str = "Reconcile the original source-locked initial and independent challenge evidence"
    required_witness: str = "Distinct valid reviews of the original publisher and slide/script scope"


def _address(value: object) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(raw.encode("utf8")).hexdigest()


def _is_sha256(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def _packet(pin: FilePin) -> dict:
    require(pin.path.is_file() and not pin.path.is_symlink(), "Pinned evidence file unavailable")
    with pin.path.open("rb") as reader:
        raw = reader.read(MAX_EVENT_BYTES + 1)
    require(len(raw) <= MAX_EVENT_BYTES and hashlib.sha256(raw).hexdigest() == pin.sha256,
            "Pinned evidence bytes changed")
    packet = json.loads(raw)
    require(type(packet) is dict, "Pinned event must be an object")
    return packet


def _check_checkout(event: SourceEvent, observe_head: Callable[[], str]) -> None:
    require(re.fullmatch(r"[0-9a-f]{40}", event.head) is not None
            and observe_head() == event.head, "Event checkout HEAD differs from the observer")


def _check_source(event: SourceEvent, source: dict) -> None:
    require(all(_sha(event.original_folder / name) == source[key]
                for name, key in SOURCE_FILES.items()),
            "Original publisher, slide or script bytes changed")


def _reconcile(event: SourceEvent, prior: dict | None) -> tuple[dict, dict]:
    queue = _packet(event.queue)
    evidence = _packet(event.independent_consensus)
    total = queue["expected_utterances"]
    require(queue.get("status") == "IMMUTABLE_ORIGINAL_GEMINI_AI_REVIEW_QUEUE"
            and queue.get("student_publication_authorized") is False
            and queue.get("original_source_folder") == str(event.original_folder.absolute())
            and type(total) is int and 0 < total <= MAX_ORIGINAL_UNITS,
            "Unverified original queue or denominator")
    jobs = queue["slide_jobs"]
    counts = {row["slide"]: row["utterance_count"] for row in jobs}
    require(len(counts) == len(jobs) and bool(counts)
            and all(type(slide) is int and 1 <= slide <= 200
                    and type(count) is int and count > 0 for slide, count in counts.items())
            and sum(counts.values()) == total, "Original slide inventory is inconsistent")
    source = {key: jobs[0][f"original_{key}_sha256"] for key in SOURCE_FILES.values()}
    require(all(_is_sha256(digest) and all(row[f"original_{key}_sha256"] == digest for row in jobs)
                for key, digest in source.items()), "Original queue has mixed source identity")
    _check_source(event, source)

    require(type(evidence.get("schema_version")) is int and evidence["schema_version"] == 1
            and evidence.get("verified_by") == CONSENSUS_VERIFIER
            and evidence.get("original_queue_sha256") == event.queue.sha256
            and evidence.get("original_source_sha256") == source,
            "Independent consensus envelope has no matching original input binding")
    consensus = evidence["result"]
    require(type(consensus) is dict, "Independent verifier result must be an object")
    accepted_rows = consensus["accepted_ai_evidence"]
    unresolved_rows = consensus["unresolved"]
    require(consensus.get("status") == CONSENSUS_STATUS
            and all(consensus.get(flag) is False for flag in (
                "AI_consensus_is_formal_math_proof", "authentic_human_academic_approval",
                "real_tts_speech_generated", "student_publication_authorized"))
            and type(accepted_rows) is list and type(unresolved_rows) is list
            and all(type(consensus.get(key)) is int and consensus[key] == expected
                    for key, expected in (("original_utterances", total),
                                          ("agreed_source_witnessed_segments", len(accepted_rows)),
                                          ("pending_or_disputed", len(unresolved_rows)))),
            "Untrusted independent consensus status, count or scope")
    row_ids = [row["utterance_id"] for row in accepted_rows + unresolved_rows]
    original_units = {f"s{slide:03d}.utterance.{index:03d}"
                      for slide, count in counts.items() for index in range(1, count + 1)}
    require(len(row_ids) == total and set(row_ids) == original_units,
            "Consensus does not partition the original slide inventory")
    require(all(row.get("two_different_original_source_explanations") is True
                and row.get("author_human_attestation") is False
                and _is_sha256(row.get("original_spoken_sha256")) for row in accepted_rows),
            "Missing independent source agreement evidence")
    unresolved = {row["utterance_id"]: row["reason"] for row in unresolved_rows}
    require(all(reason in ("NO_INITIAL_SOURCE_REVIEW", "MISSING_SECOND_INDEPENDENT_AI_PASS",
                           "UNRESOLVED_SOURCE_MATH_AI_DISAGREEMENT")
                for reason in unresolved.values()), "Unrecognized original review blocker")
    accepted = {row["utterance_id"]: _address(row) for row in accepted_rows}
    scope = _address([event.queue.sha256, source, sorted(original_units)])
    if prior is not None:
        require(prior["scope"] == scope and prior["required_units"] == total
                and prior["accepted"].items() <= accepted.items(),
                "Original scope changed or accepted evidence regressed")
    return {
        "scope": scope, "head": event.head, "source": source,
        "queue_sha256": event.queue.sha256,
        "independent_receipt_sha256": event.independent_consensus.sha256,
        "required_units": total, "accepted_units": len(accepted), "accepted": accepted,
    }, unresolved


def _quote_inputs(event: SourceEvent, source: dict) -> dict:
    if event.quote_candidates is None:
        return {}
    packet = _packet(event.quote_candidates)
    require(packet.get("status") == QUOTE_STATUS
            and all(packet.get(f"{key}_sha256") == digest for key, digest in source.items())
            and all(packet.get(flag) is False for flag in (
                "citations_are_scientific_proof", "all_mathematics_verified",
                "student_publication_authorized")), "Untrusted source quote packet")
    rows = packet["utterances"]
    inputs = {row["utterance_id"]: row["allowed_citations"] for row in rows}
    require(len(inputs) == len(rows) <= MAX_ORIGINAL_UNITS,
            "Duplicate or unbounded quote candidate units")
    return inputs


def _hold(code: str, reason: str, next_action: str, *, unit: str | None = None) -> dict:
    return {"code": code, "reason": reason, "next_allowed_action": next_action, "unit": unit}


def _first_quote(citations):
    require(type(citations) is list and citations and type(citations[0]) is dict,
            "Missing ranked publisher quote candidate")
    citation = citations[0]
    page, quote, digest = (citation.get(key) for key in
                           ("source_page", "verbatim_source_quote", "quote_sha256"))
    require(type(page) is int and page > 0 and isinstance(quote, str)
            and 8 <= len(quote) <= 800 and _is_sha256(digest)
            and hashlib.sha256(" ".join(quote.split()).encode("utf8")).hexdigest() == digest,
            "Publisher quote candidate fields or digest are invalid")
    return page, quote, digest


def _process_quote(event: SourceEvent, observe_head: Callable[[], str], cursor: dict,
                   unit: str, blocker: str, citations: list | None, work: dict,
                   save: Callable[[], None]) -> tuple[dict | None, dict]:
    if not citations:
        return None, _hold("QUOTE_INPUT_REQUIRED", blocker,
                           "Supply an exact publisher page and literal quote for the original unit",
                           unit=unit)
    # The producer's first ranked candidate is the only one admitted by this slice.
    page, quote, digest = _first_quote(citations)
    key = _address([cursor["scope"], "SOURCE_ONLY_QA", unit, page, digest])
    if key in work:
        return None, work[key]["hold"]

    _check_checkout(event, observe_head)
    _check_source(event, cursor["source"])
    task = SourceQuoteTask(
        fingerprint=key, unit=unit, target_artifact=f"outcome_router_v5.json#/work/{key}/witness",
        head=event.head, original_scope=cursor["scope"], source_sha256=cursor["source"]["source"],
        queue_evidence_sha256=event.queue.sha256, quote_evidence_sha256=event.quote_candidates.sha256,
        depends_on_consensus_sha256=event.independent_consensus.sha256,
        source_page=page, quote_sha256=digest, blocker=blocker,
    )
    record = {
        "task": asdict(task), "status": "CLAIMED", "hold": _hold(
            "UNCONFIRMED_CLAIM", "The claimed quote check has no committed result",
            "Reconcile the original claim and worker result before any further action", unit=unit),
    }
    work[key] = record
    save()
    try:
        proof = prove_source_quote_occurrence(
            source_pdf=event.original_folder / "source.pdf", expected_sha256=task.source_sha256,
            page_number=page, verbatim_quote=quote,
        )
        require(proof["quote_sha256"] == digest, "Original PDF quote witness differs")
    except (OSError, RuntimeError, ValueError) as exc:
        record.update(status="HELD", hold=_hold(
            "QUOTE_WITNESS_FAILED", str(exc),
            "Supply a different, independently located original page or quote", unit=unit))
    else:
        _check_checkout(event, observe_head)
        _check_source(event, cursor["source"])
        record.update(status="VERIFIED_SOURCE_ONLY", witness=proof, witness_sha256=_address(proof),
                      hold=_hold("INDEPENDENT_SCIENCE_REQUIRED", task.required_witness,
                                 task.successor, unit=unit))
    save()
    return record, record["hold"]


def route_event(*, state_dir: Path, event: SourceEvent | None,
                observe_head: Callable[[], str], scheduled_check: bool = False) -> dict:
    """Drain this slice's eligible work in one call, then persist its specific holds."""
    state_dir = Path(state_dir).absolute()
    if event is not None:
        inputs = [event.original_folder, event.queue.path.parent,
                  event.independent_consensus.path.parent]
        if event.quote_candidates is not None:
            inputs.append(event.quote_candidates.path.parent)
        resolved_state = state_dir.resolve()
        resolved_inputs = [root.resolve() for root in inputs]
        require(all(not resolved_state.is_relative_to(root)
                    and not root.is_relative_to(resolved_state) for root in resolved_inputs),
                "Router state must be isolated from original and evidence roots")
    cursor_path = state_dir / "outcome_router_v5.json"
    with _exclusive(state_dir):
        require(not cursor_path.is_symlink(), "Redirected V5 checkpoint")
        if cursor_path.exists():
            state = json.loads(cursor_path.read_bytes())
            require(state["schema_version"] == 1, "Unknown router checkpoint schema")
        else:
            state = {"schema_version": 1, "scheduled_checks": 0, "cursor": None,
                     "work": {}, "holds": [], "unchanged_academic_observations": 0}

        def save() -> None:
            try:
                _atomic_json(cursor_path, state)
            except OSError as exc:
                raise RuntimeError("Router checkpoint write failed") from exc

        require(type(scheduled_check) is bool, "Invalid diagnostic trigger")
        state["scheduled_checks"] += int(scheduled_check)
        new_units, completed = [], []
        consensus_verified = None
        if event is None:
            if not state["holds"]:
                state["holds"] = [_hold("EVIDENCE_EVENT_REQUIRED", "No verified work event arrived",
                                        "Wait for an original source or independent review event")]
        else:
            try:
                _check_checkout(event, observe_head)
                prior = state["cursor"]
                cursor, unresolved = _reconcile(event, prior)
                _check_checkout(event, observe_head)
                _check_source(event, cursor["source"])
            except (OSError, ValueError, KeyError, TypeError) as exc:
                consensus_verified = False
                state["holds"] = [_hold("EVENT_UNVERIFIED", str(exc),
                                        "Re-attest the exact head and original evidence before routing")]
            else:
                consensus_verified = True
                if prior is not None:
                    new_units = sorted(cursor["accepted"].keys() - prior["accepted"].keys())
                    state["unchanged_academic_observations"] = (
                        0 if new_units else state["unchanged_academic_observations"] + 1)
                state["cursor"] = cursor
                state["holds"] = [_hold("CONTINUATION_PENDING", "Consensus checkpoint committed",
                                        "Resume the verified source event to reconcile its next work")]
                save()
                try:
                    quotes = _quote_inputs(event, cursor["source"]) if unresolved else {}
                except (OSError, ValueError, KeyError, TypeError) as exc:
                    state["holds"] = [_hold("QUOTE_PACKET_UNVERIFIED", str(exc),
                                            "Supply a newly attested original quote packet")]
                else:
                    holds = []
                    for unit, blocker in sorted(unresolved.items()):
                        try:
                            record, hold = _process_quote(event, observe_head, cursor, unit,
                                                          blocker, quotes.get(unit), state["work"], save)
                        except (OSError, ValueError, KeyError, TypeError) as exc:
                            hold = _hold("QUOTE_TASK_UNVERIFIED", str(exc),
                                         "Re-attest the current checkout, source and quote input", unit=unit)
                        else:
                            if record is not None:
                                completed.append(record)
                        holds.append(hold)
                    if not unresolved:
                        holds.append(_hold(
                            "ACOUSTIC_WITNESS_REQUIRED", "Original G2 source agreement inventory is covered",
                            "Supply independent listening evidence bound to the original script and WAV SHA"))
                    state["holds"] = holds
        save()
        return {
            "status": "TERMINAL_HOLD", "holds": state["holds"], "cursor": state["cursor"],
            "consensus_event_verified": consensus_verified,
            "scheduled_checks": state["scheduled_checks"],
            "unchanged_academic_observations": state["unchanged_academic_observations"],
            "stall_escalation": state["unchanged_academic_observations"] >= 2,
            "new_g2_source_agreement_units": new_units,
            "executed_source_tasks": completed,
            "new_verified_source_qa": sum(row["status"] == "VERIFIED_SOURCE_ONLY" for row in completed),
            "student_publication_authorized": False,
        }
