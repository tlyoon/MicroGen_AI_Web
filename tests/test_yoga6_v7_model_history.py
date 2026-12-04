"""Owner-attested V7 model receipt handling, with no model process."""

import hashlib

import pytest

from test_development_yoga6_longhorizon_v7 import checkout, launch, scope, state_of, v7


def pin(label):
    return hashlib.sha256(label.encode("ascii")).hexdigest()


def reservation(sequence, *, day=1):
    return {"launch_token": f"{sequence:032x}", "source_fingerprint": pin(f"source-{sequence}"),
            "reserved_utc": f"2026-12-{day:02d}T10:{sequence:02d}:00Z",
            "reservation_sha256": pin(f"reservation-{sequence}"), "outcome": "UNCERTAIN",
            "outcome_sha256": None}


def history(*launches):
    return {"model": "gpt-6.2-sol", "reasoning_effort": "xhigh", "limit": 4,
            "daily_limit": 2, "launches": list(launches)}


def test_uncertain_signed_host_claim_allows_offline_and_refusal_latches(scope):
    _, _, manifest = scope
    first = reservation(1)
    manifest["model_history"] = history(first)
    _, code, report = launch(scope)
    assert code == 0 and report["new_verified_engineering_repairs"] == 2, report
    assert report["model"]["host_history"] == history(first)
    assert report["model"]["launches"] == report["model"]["launch_quota"] == 0
    assert report["blocked"]["model"]["code"] == "HOST_MODEL_CLAIM_UNCERTAIN_NO_REPLAY"

    stopped = {**first, "outcome": "PROVIDER_SAFETY_REFUSED", "outcome_sha256": pin("refusal")}
    manifest["model_history"] = history(stopped)
    _, code, result = launch(scope)
    assert code == 4 and result["status"] == "PROVIDER_SAFETY_REFUSED", result
    assert result["claims"] == report["claims"]
    assert result["model"]["host_history"] == history(stopped)
    manifest["model_history"] = history()
    _, code, result = launch(scope)
    assert code == 4 and result["model"]["host_history"] == history(stopped)


@pytest.mark.parametrize("fault", ["quota", "repeat", "substitution", "erase", "repin"])
def test_host_model_budget_and_original_reservations_cannot_be_replaced(scope, fault):
    _, _, manifest = scope
    manifest["offline_quota"] = 0
    first, second = reservation(1), reservation(2)
    manifest["model_history"] = history(first, second)
    _, code, held = launch(scope)
    assert code == 3 and held["claims"] == {}, held
    original = state_of(scope)
    if fault == "quota":
        manifest["model_history"] = history(first, second, reservation(3))
    elif fault == "repeat":
        duplicate = {**reservation(3, day=2), "source_fingerprint": first["source_fingerprint"]}
        manifest["model_history"] = history(first, second, duplicate)
    elif fault == "substitution":
        manifest["model_history"]["model"] = "different"
    elif fault == "erase":
        manifest["model_history"] = history(first)
    else:
        manifest["model_history"] = history({**first, "reservation_sha256": pin("replacement")}, second)
    _, code, held = launch(scope)
    assert code == 2 and held["status"] == "EXECUTION_HELD", held
    assert state_of(scope) == original


def test_missing_controller_checkpoint_cannot_reset_model_history(scope):
    _, state, manifest = scope
    manifest["offline_quota"] = 0
    manifest["model_history"] = history(reservation(1))
    assert launch(scope)[1] == 3
    checkpoint = state / v7.CHECKPOINT
    original = checkpoint.read_bytes()
    checkpoint.rename(state / "original.json")
    manifest["model_history"] = history()
    _, code, held = launch(scope)
    assert code == 2 and held["code"] == "ORIGINAL_V7_CHECKPOINT_REQUIRED", held
    assert not checkpoint.exists()
    assert (state / "original.json").read_bytes() == original
    (state / "original.json").rename(checkpoint)
    manifest["model_history"] = history(reservation(1))
    _, code, restored = launch(scope)
    assert code == 3 and restored["model"]["host_history"] == history(reservation(1))
    assert checkpoint.read_bytes() == original


def test_provider_refusal_survives_controller_checkpoint_loss(scope):
    _, state, manifest = scope
    refusal = {**reservation(1), "outcome": "PROVIDER_SAFETY_REFUSED", "outcome_sha256": pin("refusal")}
    manifest["model_history"] = history(refusal)
    _, code, stopped = launch(scope)
    assert code == 4 and stopped["claims"] == {}, stopped
    (state / v7.CHECKPOINT).rename(state / "original.json")
    manifest["model_history"] = history()
    _, code, result = launch(scope)
    assert code == 4 and result == stopped, result
    assert not (state / "w").exists()


@pytest.mark.parametrize("fault", ["missing_checkpoint", "malformed_seal"])
@pytest.mark.parametrize("signal", ["disposition", "host_history"])
def test_new_refusal_latches_while_controller_checkpoint_is_unavailable(scope, fault, signal):
    _, state, manifest = scope
    manifest["offline_quota"] = 0
    original_claim = reservation(1)
    manifest["model_history"] = history(original_claim)
    assert launch(scope)[1] == 3
    checkpoint = state / v7.CHECKPOINT
    seal = state / v7.CHECKPOINT_SEAL
    original, original_seal = checkpoint.read_bytes(), seal.read_bytes()
    if fault == "missing_checkpoint":
        checkpoint.unlink()
    else:
        seal.write_bytes(b"{")

    if signal == "disposition":
        manifest["model_disposition"] = "PROVIDER_SAFETY_REFUSED"
    else:
        manifest["model_history"] = history({
            **original_claim, "outcome": "PROVIDER_SAFETY_REFUSED", "outcome_sha256": pin("refusal"),
        })
    _, code, stopped = launch(scope)
    assert code == 4 and stopped["status"] == "PROVIDER_SAFETY_REFUSED", stopped
    assert (state / v7.PROVIDER_STOP).is_file()
    if fault == "missing_checkpoint":
        assert not checkpoint.exists()
    else:
        assert checkpoint.read_bytes() == original and seal.read_bytes() == b"{"

    checkpoint.write_bytes(original)
    seal.write_bytes(original_seal)
    manifest["model_disposition"] = "OFFLINE_ONLY"
    manifest["model_history"] = history(original_claim)
    _, code, restarted = launch(scope)
    assert code == 4 and restarted == stopped
    assert checkpoint.read_bytes() == original and seal.read_bytes() == original_seal


@pytest.mark.parametrize("conflict", ["changed_offline_approval", "incompatible_history"])
def test_new_refusal_latches_without_replacing_accepted_checkpoint(scope, conflict):
    _, state, manifest = scope
    manifest["offline_quota"] = 0
    original_claim = reservation(1)
    manifest["model_history"] = history(original_claim)
    assert launch(scope)[1] == 3
    checkpoint = state / v7.CHECKPOINT
    seal = state / v7.CHECKPOINT_SEAL
    original = checkpoint.read_bytes(), seal.read_bytes()

    refused = {**original_claim, "outcome": "PROVIDER_SAFETY_REFUSED",
               "outcome_sha256": pin("refusal")}
    manifest["model_history"] = history(refused)
    if conflict == "changed_offline_approval":
        manifest["offline_quota"] = 1
    else:
        manifest["model_history"]["limit"] = 5
    _, code, stopped = launch(scope)
    assert code == 4 and stopped["status"] == "PROVIDER_SAFETY_REFUSED", stopped
    assert stopped["model"]["host_history"] == history(original_claim)
    assert (checkpoint.read_bytes(), seal.read_bytes()) == original

    manifest["model_history"] = history(original_claim)
    manifest["offline_quota"] = 0
    assert launch(scope)[1:] == (4, stopped)
    assert (checkpoint.read_bytes(), seal.read_bytes()) == original


@pytest.mark.parametrize("fault", ["over_budget", "invalid_neighbour", "reordered"])
def test_refusal_for_original_claim_survives_invalid_host_history_update(scope, fault):
    _, state, manifest = scope
    manifest["offline_quota"] = 0
    original = reservation(1)
    accepted = history(original, reservation(2)) if fault == "reordered" else history(original)
    manifest["model_history"] = accepted
    assert launch(scope)[1] == 3
    checkpoint = state / v7.CHECKPOINT
    original_bytes = checkpoint.read_bytes()
    refusal = {**original, "outcome": "PROVIDER_SAFETY_REFUSED", "outcome_sha256": pin("refusal")}
    extra = [reservation(2), reservation(3)] if fault == "over_budget" else [None]
    manifest["model_history"] = (history(reservation(2), refusal) if fault == "reordered"
                                 else history(refusal, *extra))
    _, code, report = launch(scope)
    assert code == 4 and report["status"] == "PROVIDER_SAFETY_REFUSED", report
    assert report["model"]["host_history"] == accepted
    assert report["provider_refusal_reservation"] == refusal
    assert checkpoint.read_bytes() == original_bytes

    manifest["model_history"] = accepted
    assert launch(scope)[1:] == (4, report)


def test_invalid_history_cannot_latch_refusal_for_changed_original_claim(scope):
    _, state, manifest = scope
    manifest["offline_quota"] = 0
    original = reservation(1)
    manifest["model_history"] = history(original)
    assert launch(scope)[1] == 3
    prior = (state / v7.CHECKPOINT).read_bytes()
    changed = {**original, "reservation_sha256": pin("other reservation"),
               "outcome": "PROVIDER_SAFETY_REFUSED", "outcome_sha256": pin("refusal")}
    manifest["model_history"] = history(changed, None)
    _, code, _ = launch(scope)
    assert code == 2
    assert not (state / v7.PROVIDER_STOP).exists()
    assert (state / v7.CHECKPOINT).read_bytes() == prior


def test_checkpoint_rollback_cannot_erase_original_model_reservation(scope):
    _, state, manifest = scope
    manifest["offline_quota"] = 0
    manifest["model_history"] = history()
    assert launch(scope)[1] == 3
    checkpoint = state / v7.CHECKPOINT
    older = checkpoint.read_bytes()
    manifest["model_history"] = history(reservation(1))
    assert launch(scope)[1] == 3
    current = checkpoint.read_bytes()
    checkpoint.write_bytes(older)
    manifest["model_history"] = history()
    _, code, held = launch(scope)
    assert code == 2 and held.get("code") == "ORIGINAL_V7_CHECKPOINT_REQUIRED", held
    assert checkpoint.read_bytes() == older
    checkpoint.write_bytes(current)
    manifest["model_history"] = history(reservation(1))
    _, code, restored = launch(scope)
    assert code == 3 and restored["model"]["host_history"] == history(reservation(1))
    assert checkpoint.read_bytes() == current


def test_rollback_of_checkpoint_and_seal_cannot_erase_new_reservation(scope):
    _, state, manifest = scope
    manifest["offline_quota"] = 0
    manifest["model_history"] = history(reservation(1))
    assert launch(scope)[1] == 3
    checkpoint = state / v7.CHECKPOINT
    seal = state / v7.CHECKPOINT_SEAL
    previous = checkpoint.read_bytes(), seal.read_bytes()

    manifest["model_history"] = history(reservation(1), reservation(2))
    assert launch(scope)[1] == 3
    current = checkpoint.read_bytes(), seal.read_bytes()
    checkpoint.write_bytes(previous[0])
    seal.write_bytes(previous[1])
    manifest["model_history"] = history(reservation(1))
    _, code, held = launch(scope)
    assert code == 2 and held.get("code") == "ORIGINAL_V7_CHECKPOINT_REQUIRED", held
    assert (checkpoint.read_bytes(), seal.read_bytes()) == previous

    checkpoint.write_bytes(current[0])
    seal.write_bytes(current[1])
    manifest["model_history"] = history(reservation(1), reservation(2))
    _, code, restored = launch(scope)
    assert code == 3 and restored["model"]["host_history"] == manifest["model_history"]
    assert (checkpoint.read_bytes(), seal.read_bytes()) == current


def test_interrupted_commit_witness_reconciles_exact_pending_checkpoint(scope):
    _, state, manifest = scope
    manifest["offline_quota"] = 0
    manifest["model_history"] = history(reservation(1))
    assert launch(scope)[1] == 3
    seal = state / v7.CHECKPOINT_SEAL
    original_seal = seal.read_bytes()

    manifest["model_history"] = history(reservation(1), reservation(2))
    _, code, result = launch(scope, fault=("MICROGEN_V7_TEST_EXIT_AFTER_WITNESS", "1"))
    assert code == 91, result
    assert seal.read_bytes() == original_seal
    assert (state / v7.PENDING_CHECKPOINT).is_file()
    _, code, resumed = launch(scope)
    assert code == 3 and resumed["model"]["host_history"] == manifest["model_history"]
    assert not (state / v7.PENDING_CHECKPOINT).exists()
    assert seal.read_bytes() != original_seal


def test_interrupted_sealed_checkpoint_resumes_with_next_dispatch(scope):
    _, state, manifest = scope
    manifest["model_history"] = history(reservation(1))
    _, code, output = launch(scope, fault=("MICROGEN_V7_TEST_EXIT_AFTER_SEAL", "1"))
    assert code == 90, output
    assert (state / v7.PENDING_CHECKPOINT).is_file()
    assert not (state / v7.CHECKPOINT).exists() and not (state / "w").exists()
    _, code, report = launch(scope)
    assert code == 0 and report["new_verified_engineering_repairs"] == 2, report
    assert report["model"]["host_history"] == history(reservation(1))
    assert all(proof["pid"] > 0 for record in report["records"].values() for proof in record["receipts"])
    assert not (state / v7.PENDING_CHECKPOINT).exists()
    assert launch(scope)[1] == 3


def test_missing_checkpoint_commit_record_holds_activated_state(scope):
    _, state, manifest = scope
    manifest["offline_quota"] = 0
    manifest["model_history"] = history(reservation(1))
    assert launch(scope)[1] == 3
    checkpoint = (state / v7.CHECKPOINT).read_bytes()
    seal = state / v7.CHECKPOINT_SEAL
    original = seal.read_bytes()
    seal.unlink()
    _, code, held = launch(scope)
    assert code == 2 and held.get("code") == "ORIGINAL_V7_CHECKPOINT_REQUIRED", held
    assert (state / v7.CHECKPOINT).read_bytes() == checkpoint
    seal.write_bytes(original)
    assert launch(scope)[1] == 3


def test_first_host_reservation_can_arrive_after_offline_activation(scope):
    _, state, manifest = scope
    manifest["offline_quota"] = 0
    _, code, initial = launch(scope)
    assert code == 3 and initial["blocked"]["model"]["code"] == "NO_MODEL_PERMISSION"
    manifest["model_history"] = history(reservation(1))
    _, code, current = launch(scope)
    assert code == 3 and current["blocked"]["model"]["code"] == "HOST_MODEL_CLAIM_UNCERTAIN_NO_REPLAY", current
    assert current["identity"] == initial["identity"] and current["claims"] == initial["claims"]
    checkpoint = (state / v7.CHECKPOINT).read_bytes()
    del manifest["model_history"]
    _, code, held = launch(scope)
    assert code == 2 and held["status"] == "EXECUTION_HELD", held
    assert checkpoint == (state / v7.CHECKPOINT).read_bytes()

def test_owner_authorized_new_host_budget_accepts_eight_distinct_reservations():
    from selenium_pipeline import development_yoga6_longhorizon_model_v7 as model

    expanded = history(*(reservation(seq) for seq in range(1, 9)))
    expanded["limit"] = 64
    expanded["daily_limit"] = 8
    assert model.reconcile(expanded, None) == expanded
    assert model.hold(expanded)["code"] == "HOST_MODEL_CLAIM_UNCERTAIN_NO_REPLAY"
    over_daily = {**expanded, "launches": [*expanded["launches"], reservation(9)]}
    with pytest.raises((ValueError, RuntimeError, TypeError)):
        model.reconcile(over_daily, None)
    over_total = {**expanded, "limit": 65}
    with pytest.raises((ValueError, RuntimeError, TypeError)):
        model.reconcile(over_total, None)
    over_daily_limit = {**expanded, "daily_limit": 11}
    with pytest.raises((ValueError, RuntimeError, TypeError)):
        model.reconcile(over_daily_limit, None)


def test_existing_signed_model_budget_cannot_silently_increase_or_erase_claim():
    from selenium_pipeline import development_yoga6_longhorizon_model_v7 as model

    original = history(reservation(1), reservation(2))
    assert model.reconcile(original, None) == original
    changed_budget = {**original, "limit": 64, "daily_limit": 8}
    with pytest.raises((ValueError, RuntimeError, TypeError)):
        model.reconcile(changed_budget, original)
    changed_claim = {**original, "launches": [reservation(2), reservation(1)]}
    with pytest.raises((ValueError, RuntimeError, TypeError)):
        model.reconcile(changed_claim, original)


def test_owner_signed_daily_budget_8_to_10_keeps_lifetime_and_reservations():
    original = {**history(*(reservation(seq) for seq in range(1, 9))),
                "limit": 64, "daily_limit": 8, "budget_day": "UTC+08:00"}
    approved = {**original, "daily_limit": 10,
                "launches": [*original["launches"], reservation(9), reservation(10)]}
    assert v7.model.reconcile(approved, original) == approved
    assert v7.model.reconcile(approved, None) == approved
    for changed in ({**approved, "limit": 63}, {**approved, "budget_day": "UTC"},
                    {**approved, "launches": approved["launches"][1:]},
                    {**approved, "launches": [*approved["launches"], reservation(11)]}):
        with pytest.raises(ValueError):
            v7.model.reconcile(changed, original)


def malaysia_day_rollover():
    return {
        **history(*(reservation(seq) for seq in range(1, 9)), {
            **reservation(9), "reserved_utc": "2026-12-01T16:00:00Z",
        }),
        "limit": 64, "daily_limit": 8, "budget_day": "UTC+08:00",
    }


def test_owner_host_day_rollover_and_refusal_reconcile_through_controller(scope):
    _, state, manifest = scope
    manifest["offline_quota"] = 0
    history = malaysia_day_rollover()
    manifest["model_history"] = history
    _, code, held = launch(scope)
    assert code == 3 and held["model"]["host_history"] == history, held
    assert held["blocked"]["model"]["code"] == "HOST_MODEL_CLAIM_UNCERTAIN_NO_REPLAY"

    original = history["launches"][-1]
    history["launches"][-1] = {**original, "outcome": v7.model.REFUSED,
                               "outcome_sha256": pin("original-terminal-refusal")}
    _, code, stopped = launch(scope)
    assert code == 4 and stopped["model"]["host_history"] == history, stopped
    assert (state / v7.PROVIDER_STOP).is_file() and stopped["claims"] == {}


def test_signed_host_budget_uses_one_immutable_day_boundary():
    approved = malaysia_day_rollover()
    # These reservations fit only when the approved day starts at 16:00 UTC.
    assert v7.model.reconcile(approved, None) == approved
    legacy = {k: value for k, value in approved.items() if k != "budget_day"}
    with pytest.raises(ValueError, match="daily budget exceeded"):
        v7.model.reconcile(legacy, None)

    prior = {**legacy, "launches": legacy["launches"][:-1]}
    with pytest.raises(ValueError, match="budget or history was removed"):
        v7.model.reconcile(approved, prior)
    # These nine UTC timestamps span two dates but fall on a single host day.
    same_day = {**approved, "launches": [
        {**row, "reserved_utc": f"2026-12-01T16:{index:02d}:00Z"}
        for index, row in enumerate(approved["launches"][:-1])
    ] + [reservation(9, day=2)]}
    with pytest.raises(ValueError, match="daily budget exceeded"):
        v7.model.reconcile(same_day, None)
