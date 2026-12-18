"""Protected, evidence-only technical source publication policy."""
from .development_five_gates_v1 import require
from .development_hp_qa_process_v1 import encode, sha
from .development_hp_protected_integration_v1 import REPO

POLICY_PATH = "development_specs/maw_automatic_tested_source_publication_v1.json"
POLICY_SHA256 = "90dc4c8cee6625aba89b773f9da8d2fd4d6e9b75bd2b80d9899b3059252ed6ec"
KIND = "maw_authorization_lifecycle"
SIGNATURE = "MAW_SOURCE_PROMOTION_REQUIRES_PER_CANDIDATE_AUTHORIZATION"
MECHANISM = "PROTECTED_POLICY_AUTOMATIC_INDEPENDENT_QA_SOURCE_PUBLICATION"
# Registry data may append recovery entries, which is normal for a repair. The
# code interpreting the data and actually authorizing effects must be protected.
EFFECT_CONSUMERS = (
    "selenium_pipeline/development_maw_automatic_source_publication_v1.py",
    "selenium_pipeline/development_maw_authorization_lifecycle_v1.py",
    "selenium_pipeline/development_maw_lifecycle_controller_v1.py",
    "selenium_pipeline/development_hp_integration_controller_v1.py",
    "selenium_pipeline/development_hp_protected_integration_v1.py",
    "selenium_pipeline/recovery_registry.py",
    "scripts/verified_git_integration_v1.py",
)

def verify(*, operand, candidate, plan, protected_policy, local_policy, consumers,
           qa, custody, repository, actor, owner_id, protection, session_sha256):
    require(sha(protected_policy) == POLICY_SHA256 and local_policy == protected_policy,
            "MAW_AUTOMATIC_SOURCE_POLICY_CHANGED")
    require(set(consumers) == set(EFFECT_CONSUMERS) and
            all(old == new for old, new in consumers.values()),
            "MAW_AUTOMATIC_SOURCE_EFFECT_CONSUMER_NOT_PROTECTED")
    require(repository["full_name"] == REPO and repository["owner"]["id"] == owner_id
            and actor["id"] == owner_id and repository["owner"]["login"] == "tlyoon"
            and actor["login"] == "tlyoon" and repository["owner"]["type"] == actor["type"] == "User",
            "MAW_AUTOMATIC_SOURCE_CONTROLLER_IDENTITY_REQUIRED")
    require(operand["repository"] == REPO and operand["existing_pr"] is None
            and candidate["pr"] is None and operand["branch"] == candidate["branch"] == plan["branch"]
            and operand["branch"].startswith(("fix/", "repair/", "review/", "codex/"))
            and operand["branch"] not in ("main", "master")
            and operand["base"] == candidate["base"]
            and operand["head"] == plan["head"] and operand["tree"] == plan["tree"]
            and operand["candidate_sha256"] == plan["candidate_sha256"]
            and all(operand[n] == candidate[n] for n in ("source_sha256", "patch_sha256", "qa_result_sha256"))
            and operand["merge_authorized"] is False and operand["runtime_authorized"] is False,
            "MAW_AUTOMATIC_SOURCE_OPERAND_CHANGED_OR_OUTSIDE_SCOPE")
    require(qa["state"] == "VERIFIED" and qa["qa_sha256"] == candidate["qa_result_sha256"],
            "MAW_AUTOMATIC_SOURCE_ORIGINAL_QA_REQUIRED")
    require(custody["state"] == "VERIFIED", "MAW_AUTOMATIC_SOURCE_CUSTODY_REQUIRED")
    require(protection["state"] == "VERIFIED" and protection["original_sha256"] == operand["protection_sha256"]
            and session_sha256 == operand["owner_session_sha256"],
            "MAW_AUTOMATIC_SOURCE_PROTECTION_OR_SESSION_CHANGED")
    return dict(state="VERIFIED", reason="AUTOMATIC_TESTED_SOURCE_PUBLICATION",
                operation="SOURCE_ACCEPT_AND_PUBLISH", effect_authorized=True,
                operand_sha256=sha(encode(operand)), policy_sha256=POLICY_SHA256,
                original_qa_sha256=qa["qa_sha256"],
                protected_effect_consumers={n:sha(pair[0]) for n,pair in consumers.items()},
                human_authorization_required=False, independent_peer_review=False,
                merge_authorized=False, runtime_authorized=False, provider_calls=0)
