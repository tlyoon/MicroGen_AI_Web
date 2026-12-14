"""Independent Windows QA for current vs historical Yoga6 progress accounting."""
from pathlib import Path
import hashlib
import json
import sqlite3

import pytest

from selenium_pipeline import development_zeno_governor_v1 as gov
from selenium_pipeline.development_zeno_live_code_v1 import (
    DispatchEvidenceHold, read_live_dispatch,
)

MAIN = "a" * 40
OLDER = "b" * 40


def ledger(root, status, *, main=MAIN, tamper=None,
           academic=False, publication=False):
    path = root / "reviewed_next_task_v1" / "reviewed_codex_dispatch_v1.sqlite3"
    path.parent.mkdir(exist_ok=True, parents=True)
    body = json.dumps({
        "status": status,
        "main_sha": main,
        "academic_progress": academic,
        "student_publication_authorized": publication,
        "task_id": "codex-" + "a" * 48,
    }, sort_keys=True).encode()
    sha = hashlib.sha256(body).hexdigest()
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE IF NOT EXISTS checkpoints "
                   "(sha256 TEXT PRIMARY KEY, evidence BLOB NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS tasks "
                   "(id TEXT PRIMARY KEY, target TEXT NOT NULL, phase TEXT NOT NULL)")
        db.execute("INSERT OR IGNORE INTO tasks VALUES (?,?,?)",
                   ("codex-" + "a" * 48, "tests/test_found_technical_v1.py",
                    "INTEGRATED"))
        db.execute("INSERT OR IGNORE INTO checkpoints VALUES(?,?)",
                   (tamper or sha, body))
    return sha


def known(kind, signature):
    assert (kind, signature) == (gov.KIND, gov.SIGNATURE)
    return gov.MECHANISM


def test_missing_current_ledger_keeps_historical_evidence(tmp_path):
    assert read_live_dispatch(tmp_path, MAIN) is None


def test_current_scope_exhaustion_is_safe_terminal_not_a_new_error(tmp_path):
    sha = ledger(tmp_path, "VERIFIED_TECHNICAL_SCOPE_EXHAUSTED")
    seen = read_live_dispatch(tmp_path, MAIN)
    assert seen["status"] == "VERIFIED_TECHNICAL_SCOPE_EXHAUSTED"
    assert seen["evidence_sha256"] == sha
    row = gov.observe(state_dir=tmp_path, main_sha=MAIN,
                      summary={"status": "VERIFIED_CURRENT_CODE_DISPATCH_EVIDENCE",
                               "engineering_dispatch": seen},
                      known_lookup=known)
    assert row["status"] == "REVIEWED_ENGINEERING_SCOPE_COMPLETE"
    assert row["progress_verified"] is False
    assert row["engineering_progress_verified"] is False
    assert row["root_cause_work_item"] is None
    assert row["provider_sends"] == 0


def test_code_journal_receipt_counts_once_never_as_academic(tmp_path):
    sha = ledger(tmp_path, "INTEGRATED")
    source = read_live_dispatch(tmp_path, MAIN)
    for index in range(2):
        result = gov.observe(state_dir=tmp_path, main_sha=MAIN,
                             summary={"status": "VERIFIED_CURRENT_CODE_DISPATCH_EVIDENCE",
                                      "engineering_dispatch": source},
                             known_lookup=known)
        assert result["status"] == "CODE_INTEGRATED_ACADEMIC_ACCEPTANCE_STILL_PENDING"
        assert result["engineering_progress_verified"] is (index == 0)
        assert result["engineering_nonprogress_cycles"] == index
        assert result["academic_nonprogress_cycles"] == index+1
        assert result["progress_verified"] is False
        assert result["high_water"] == {}
        assert result["root_cause_work_item"] is None
    assert gov._read_state(tmp_path / gov.STATE_NAME)[
        "last_engineering_integrated_sha256"] == sha


def test_checkpoint_from_old_source_not_recent_progress(tmp_path):
    ledger(tmp_path, "INTEGRATED", main=OLDER)
    assert read_live_dispatch(tmp_path, MAIN) is None


@pytest.mark.parametrize("tamper,academic,pub", [
    ("f" * 64, False, False),
    (None, True, False),
    (None, False, True),
])
def test_rejected_tampered_or_unauthorized_receipt(tmp_path, tamper, academic, pub):
    ledger(tmp_path, "INTEGRATED", tamper=tamper, academic=academic,
           publication=pub)
    with pytest.raises(DispatchEvidenceHold):
        read_live_dispatch(tmp_path, MAIN)


def test_live_review_hold_is_current_blocker_not_legacy_source(tmp_path):
    ledger(tmp_path, "HELD_REVIEW")
    source = read_live_dispatch(tmp_path, MAIN)
    result = gov.observe(state_dir=tmp_path, main_sha=MAIN,
                         summary={"status": "AUTONOMOUS_CODE_CYCLE_HELD",
                                  "engineering_dispatch": source},
                         known_lookup=known)
    assert result["engineering_code_status"] == "HELD_REVIEW"
    assert result["status"] == "CONTINUE_ORIGINAL_VERIFIED_STAGE"
    assert result["engineering_progress_verified"] is False


def test_owner_observation_uses_live_code_not_old_immutable_owner(tmp_path):
    import subprocess
    import shutil
    from selenium_pipeline.development_universal_integration_contract_v1 import (
        AGENT, POLICY, DOCUMENT,
    )

    def git(*args):
        finished = subprocess.run(["git", *map(str, args)],
                                  capture_output=True, text=True, timeout=35)
        assert finished.returncode == 0, (args, finished.stderr)
        return finished.stdout.strip()

    project = tmp_path / "protected"
    project.mkdir()
    remote = tmp_path / "github.git"
    git("init", "--bare", remote)
    git("-C", project, "init", "-b", "main")
    git("-C", project, "config", "user.name", "QA")
    git("-C", project, "config", "user.email", "qa@example.invalid")
    original_root = Path(__file__).resolve().parents[1]
    from tests.hp_ci_fixture_support_v1 import contract_fixture_paths
    for name in contract_fixture_paths():
        path = project / name
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(original_root / name, path)
    target = project / "tests" / "test_found_technical_v1.py"
    target.parent.mkdir(exist_ok=True)
    target.write_text("def test_control(): assert True\n", encoding="utf8")
    git("-C", project, "add", ".")
    git("-C", project, "commit", "-m", "Approved exact source")
    git("-C", project, "remote", "add", "github", remote)
    git("-C", project, "push", "github", "main")
    current = git("-C", project, "rev-parse", "HEAD")
    root = tmp_path / "control"
    root.mkdir()
    owner = root / "automatic_continuation_v1.json"
    raw = (json.dumps({"launches": 13, "last": {"state": "HELD",
            "note": "Transport timeout has no preserved source requiring repair"}},
            sort_keys=True) + "\n").encode()
    owner.write_bytes(raw)
    receipt = ledger(root, "INTEGRATED", main=current)
    one = gov.owner_observation(state_dir=root, owner_ledger=owner, repo=project)
    assert one["status"] == "CODE_INTEGRATED_ACADEMIC_ACCEPTANCE_STILL_PENDING"
    assert one["engineering_code_status"] == "INTEGRATED"
    assert one["engineering_progress_verified"] is True
    assert one["progress_verified"] is False
    assert one["actual_owner_launches"] == 13
    assert one["root_cause_work_item"] is None
    assert owner.read_bytes() == raw
    two = gov.owner_observation(state_dir=root, owner_ledger=owner, repo=project)
    assert two["engineering_progress_verified"] is False
    assert two["status"] == "CODE_INTEGRATED_ACADEMIC_ACCEPTANCE_STILL_PENDING"
    assert two["high_water"] == {}

    # The next protected current-source checkout with no runnable test is a
    # scoped completion, not a revival of the old transport failure.
    with sqlite3.connect(root / "reviewed_next_task_v1" /
                         "reviewed_codex_dispatch_v1.sqlite3") as db:
        content = json.dumps({"status": "VERIFIED_TECHNICAL_SCOPE_EXHAUSTED",
                              "main_sha": current, "academic_progress": False,
                              "student_publication_authorized": False}).encode()
        db.execute("INSERT INTO checkpoints VALUES (?, ?)",
                   (hashlib.sha256(content).hexdigest(), content))
    three = gov.owner_observation(state_dir=root, owner_ledger=owner, repo=project)
    assert three["status"] == "REVIEWED_ENGINEERING_SCOPE_COMPLETE"
    assert three["progress_verified"] is False
    assert three["root_cause_work_item"] is None


def test_fresh_protected_main_without_code_checkpoint_does_not_replay_run13(tmp_path):
    import subprocess
    import shutil
    from selenium_pipeline.development_universal_integration_contract_v1 import (
        AGENT, POLICY, DOCUMENT,
    )

    def git(*args):
        p = subprocess.run(["git", *map(str,args)], capture_output=True,
                           text=True, timeout=30)
        assert p.returncode == 0, (args,p.stderr)
        return p.stdout.strip()

    repo = tmp_path/"source"
    repo.mkdir()
    remote = tmp_path/"remote.git"
    git("init","--bare",remote)
    git("-C",repo,"init","-b","main")
    git("-C",repo,"config","user.name","QA")
    git("-C",repo,"config","user.email","qa@example.invalid")
    original = Path(__file__).resolve().parents[1]
    from tests.hp_ci_fixture_support_v1 import contract_fixture_paths
    for name in contract_fixture_paths():
        file = repo/name
        file.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(original/name,file)
    git("-C",repo,"add",".")
    git("-C",repo,"commit","-m","Reviewed source v1")
    git("-C",repo,"remote","add","github",remote)
    git("-C",repo,"push","github","main")
    prior = git("-C",repo,"rev-parse","HEAD")
    owner_root = tmp_path/"control"
    owner_root.mkdir()
    owner_ledger = owner_root/"automatic_continuation_v1.json"
    historical = json.dumps({"launches":13,"last":{"state":"HELD",
        "note":"Transport timeout has no preserved source requiring repair"}}).encode()
    owner_ledger.write_bytes(historical)
    ledger(owner_root,"HELD_REVIEW",main=prior)

    new_marker = repo/"approved_main_extension.txt"
    new_marker.write_text("reviewed extension",encoding="utf8")
    git("-C",repo,"add","approved_main_extension.txt")
    git("-C",repo,"commit","-m","New reviewed main")
    git("-C",repo,"push","github","main")
    current=git("-C",repo,"rev-parse","HEAD")
    assert current!=prior
    first=gov.owner_observation(state_dir=owner_root, owner_ledger=owner_ledger,
                                repo=repo)
    assert first["status"]=="WAIT_CURRENT_MAIN_DISPATCH_CHECKPOINT"
    assert first["root_cause_work_item"] is None
    assert first["progress_verified"] is False
    for i in range(3):
        result=gov.owner_observation(state_dir=owner_root,
                                     owner_ledger=owner_ledger,repo=repo)
    assert result["status"]=="ARCHITECTURAL_ROOT_CAUSE_ESCALATION"
    assert "current" not in result or result["source_main_sha"]==current
    assert result["root_cause_work_item"] is not None
    rootcause=json.loads(Path(result["root_cause_work_item"]).read_bytes())
    assert rootcause["blocker"]=="CURRENT_MAIN_CODE_CHECKPOINT_NOT_YET_VERIFIED"
    assert owner_ledger.read_bytes()==historical


@pytest.mark.parametrize("status", [
    "MODEL_EXITED", "POSTWORKER_PROMOTION_PENDING",
    "MODEL_INTENT", "CLAIM_INTENT", "REMOTE_TASK_CLAIM_VERIFIED",
])
def test_real_codex_source_task_lifecycle_is_current_engineering_work(tmp_path, status):
    ledger(tmp_path, status)
    checked = read_live_dispatch(tmp_path, MAIN)
    assert checked["status"] == status
    outcome = gov.observe(
        state_dir=tmp_path, main_sha=MAIN,
        summary={"status": "VERIFIED_CURRENT_CODE_DISPATCH_EVIDENCE",
                 "engineering_dispatch": checked},
        known_lookup=known,
    )
    assert outcome["status"] == "REVIEWED_CODE_TASK_IN_PROGRESS"
    assert outcome["engineering_progress_verified"] is False
    assert outcome["progress_verified"] is False
    assert outcome["high_water"] == {}
    assert outcome["root_cause_work_item"] is None


def test_model_failure_is_current_hold_not_historical_success(tmp_path):
    ledger(tmp_path, "MODEL_FAILED")
    checked = read_live_dispatch(tmp_path, MAIN)
    summary = {"status": "AUTONOMOUS_CODE_CYCLE_HELD",
               "live_engineering_reason": "MODEL_FAILED",
               "engineering_dispatch": checked}
    first = gov.observe(state_dir=tmp_path, main_sha=MAIN,
                        summary=summary, known_lookup=known)
    assert first["status"] == "CONTINUE_ORIGINAL_VERIFIED_STAGE"
    assert first["engineering_progress_verified"] is False
    assert first["high_water"] == {}
    later = None
    for _ in range(3):
        later = gov.observe(state_dir=tmp_path, main_sha=MAIN,
                            summary=summary, known_lookup=known)
    assert later["status"] == "ARCHITECTURAL_ROOT_CAUSE_ESCALATION"
    receipt = json.loads(Path(later["root_cause_work_item"]).read_bytes())
    assert receipt["blocker"] == "CURRENT_REVIEWED_CODEX_MODEL_FAILED"


def test_unrecognized_source_dispatch_status_fails_closed(tmp_path):
    ledger(tmp_path, "CREATED_BY_UNREVIEWED_MODEL")
    with pytest.raises(DispatchEvidenceHold,
                       match="LIVE_CODE_JOURNAL_UNAUTHORIZED_STATUS"):
        read_live_dispatch(tmp_path, MAIN)
