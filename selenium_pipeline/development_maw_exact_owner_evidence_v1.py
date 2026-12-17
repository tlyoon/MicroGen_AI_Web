"""MAW exact-owner authorization evidence selector (source proposal, no effects).

Only an independently authenticated GitHub repository owner can provide the
decision. Local chat copies, caller-provided login strings and CI are not a
peer review. Production admission and protected release are separate.
"""
from datetime import datetime, timezone, timedelta
import re

REPO = "tlyoon/MicroGen_AI_Web"
POLICY = "e595a7d3691595a016e3f7f4ab2945d2262b6b42750b66410b554059a2579f22"
HEX40 = re.compile(r"[0-9a-f]{40}\Z")
HEX64 = re.compile(r"[0-9a-f]{64}\Z")
MARKER = "MAW_OWNER_EXACT_RELEASE_V1"

def _hold(reason):
    return {"state": "HELD", "reason": reason, "effect_authorized": False}

def statement(pr, head, packet):
    return (f"{MARKER}\nRepository: {REPO}\nPolicy SHA-256: {POLICY}\n"
            f"PR: {pr}\nHead: {head}\nRelease packet SHA-256: {packet}\n"
            "I confirm my prior policy adoption and exact release authorization. "
            "I have reviewed the exact diff, independent native QA and exact-head CI "
            "and accept responsibility for this technical release, subject to unchanged server protections.")

def _date(value):
    if not isinstance(value, str) or not value.endswith("Z"):
        raise ValueError("UTC_REQUIRED")
    return datetime.fromisoformat(value[:-1] + "+00:00")

def select_owner_evidence(*, repository, owner, actor, pr, head, packet,
                          comments, reviews, complete, now):
    """Validate readback only. Caller must get all values from original sources.

    A GitHub comment authenticates the account's decision, not independent QA.
    This function never issues a merge/grant and does not accept a chat copy.
    No comment edit or revocation is accepted as a fresh approval.
    """
    try:
        if (repository != REPO or type(pr) is not int or pr < 1
                or not isinstance(head, str) or not HEX40.fullmatch(head)
                or not isinstance(packet, str) or not HEX64.fullmatch(packet)):
            return _hold("WRONG_RELEASE_OPERAND")
        if (type(owner.get("id")) is not int or owner["id"] <= 0
                or owner.get("login") != "tlyoon" or owner.get("type") != "User"
                or actor.get("id") != owner["id"] or actor.get("login") != owner["login"]
                or actor.get("type") != "User"):
            return _hold("AUTHENTIC_REPOSITORY_OWNER_REQUIRED")
        if complete is not True or type(comments) is not list or type(reviews) is not list:
            return _hold("INCOMPLETE_ORIGINAL_DISCUSSION")
        if not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() != timedelta(0):
            return _hold("UTC_CLOCK_REQUIRED")
        latest_reviews = {}
        for review in sorted(reviews, key=lambda r: r["id"]):
            if review["state"] in ("APPROVED", "CHANGES_REQUESTED", "DISMISSED"):
                latest_reviews[review["user"]["id"]] = review["state"]
        if "CHANGES_REQUESTED" in latest_reviews.values():
            return _hold("UNRESOLVED_CHANGES_REQUESTED")
        decisions = [c for c in comments if c["user"].get("id") == owner["id"]
                     and c["user"].get("login") == owner["login"]
                     and c["user"].get("type") == "User"
                     and c["body"].splitlines()[0:1] in ([MARKER], [MARKER+" REVOKE"])]
        if not decisions:
            return _hold("AUTHENTIC_EXACT_OWNER_COMMENT_REQUIRED")
        ids = [c["id"] for c in decisions]
        if any(type(i) is not int or i <= 0 for i in ids) or len(ids) != len(set(ids)):
            return _hold("AMBIGUOUS_OWNER_DECISION")
        c = max(decisions, key=lambda x: (_date(x["updated_at"]), x["id"]))
        if c["body"].replace("\r\n", "\n").strip() != statement(pr, head, packet):
            return _hold("LATEST_OWNER_DECISION_REVOKED_OR_SCOPE_CHANGED")
        issued, updated = _date(c["created_at"]), _date(c["updated_at"])
        if issued != updated or not issued <= now < issued+timedelta(hours=2):
            return _hold("OWNER_DECISION_EDITED_EXPIRED_OR_FUTURE")
        return {"state": "VERIFIED_EVIDENCE_ONLY", "route": "OWNER_EXACT_HEAD",
                "owner_comment_id": c["id"], "issued": c["created_at"],
                "head": head, "packet": packet, "effect_authorized": False,
                "independent_peer_review": False}
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
        return _hold("MALFORMED_ORIGINAL_EVIDENCE")
