"""Reconcile owner-signed host model reservations without invoking a provider."""

from collections import Counter
from datetime import datetime
import re

from . import development_yoga6_dev_worker_v1 as worker
from .recovery_registry import lookup_mechanism


SIGNATURE = "YOGA6_V7_HOST_MODEL_RESERVATIONS"
MECHANISM = "RECONCILE_FINITE_HOST_RESERVATIONS_WITHOUT_MODEL_REPLAY"
REFUSED = "PROVIDER_SAFETY_REFUSED"
OUTCOMES = {"UNCERTAIN", "COMPLETED", "FAILED", REFUSED}
SHA = re.compile(r"[a-f0-9]{64}\Z")
TOKEN = re.compile(r"[a-f0-9]{32}\Z")
UTC = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z\Z", re.ASCII)
RESERVATION = ("launch_token", "source_fingerprint", "reserved_utc", "reservation_sha256")


def reconcile(history, previous):
    """Accept only original reservations and independently pinned resolutions."""
    require = worker.require
    require(lookup_mechanism("yoga6_dev_code_supervisor", SIGNATURE) == MECHANISM,
            "Missing registered V7 host model reconciliation")
    require(type(history) is dict
            and set(history) == {"model", "reasoning_effort", "limit", "daily_limit", "launches"}
            and history["model"] == worker.MODEL and history["reasoning_effort"] == worker.EFFORT
            and type(history["limit"]) is int and 0 <= history["limit"] <= 64
            and type(history["daily_limit"]) is int and 0 <= history["daily_limit"] <= 8
            and type(history["launches"]) is list and len(history["launches"]) <= history["limit"],
            "Invalid finite V7 host model budget or model identity")
    launches = history["launches"]
    for launch in launches:
        require(type(launch) is dict and set(launch) == {*RESERVATION, "outcome", "outcome_sha256"}
                and TOKEN.fullmatch(launch["launch_token"])
                and SHA.fullmatch(launch["source_fingerprint"])
                and SHA.fullmatch(launch["reservation_sha256"])
                and UTC.fullmatch(launch["reserved_utc"]) and launch["outcome"] in OUTCOMES,
                "Invalid attested V7 host model reservation")
        datetime.fromisoformat(launch["reserved_utc"])
        proof = launch["outcome_sha256"]
        require(proof is None if launch["outcome"] == "UNCERTAIN" else (
            isinstance(proof, str) and SHA.fullmatch(proof)), "Missing original host model outcome pin")
    days = Counter(row["reserved_utc"][:10] for row in launches)
    require(all(count <= history["daily_limit"] for count in days.values()),
            "Finite V7 host model daily budget exceeded")
    for field in ("launch_token", "source_fingerprint", "reservation_sha256"):
        require(len({row[field] for row in launches}) == len(launches),
                "Original V7 host model launch or source would be replayed")
    times = [row["reserved_utc"] for row in launches]
    require(times == sorted(times), "Out-of-order V7 host model history")

    if previous is not None:
        original = previous["launches"]
        require(len(launches) >= len(original) and all(
            history[key] == previous[key] for key in ("limit", "daily_limit")
        ), "Original V7 host model budget or history was removed")
        for old, new in zip(original, launches):
            require(old == new or (old["outcome"] == "UNCERTAIN" and all(
                old[key] == new[key] for key in RESERVATION
            )), "Original V7 host model reservation or settled outcome changed")
    return history


def hold(history):
    if history is not None:
        if any(row["outcome"] == "UNCERTAIN" for row in history["launches"]):
            return {"code": "HOST_MODEL_CLAIM_UNCERTAIN_NO_REPLAY",
                    "missing_capability": "AUTHENTICATED_ORIGINAL_HOST_MODEL_OUTCOME",
                    "reason": "An original host reservation has no attested terminal receipt"}
        if len(history["launches"]) >= history["limit"]:
            return {"code": "HOST_MODEL_BUDGET_EXHAUSTED",
                    "missing_capability": "OWNER_REVIEW_OF_EXHAUSTED_HOST_BUDGET",
                    "reason": "All host launch reservations remain charged to the finite budget"}
    return {"code": "NO_MODEL_PERMISSION", "missing_capability": "OWNER_APPROVED_ISOLATED_CODEX_AUTHORING",
            "reason": "The staged runner has zero provider launch authority"}
