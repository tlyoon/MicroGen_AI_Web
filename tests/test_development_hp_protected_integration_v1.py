"""Deterministic offline L1 adversaries. Remote/owner effects are explicit fixtures.

No fixture is independent QA, actual owner consent, hosted CI or deployment.
"""
import copy
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from selenium_pipeline import development_hp_protected_integration_v1 as l1
from selenium_pipeline import development_hp_integration_controller_v1 as native
from selenium_pipeline.development_five_gates_v1 import ContinuityHold
from selenium_pipeline.development_hp_qa_process_v1 import encode, sha

ROOT = Path(__file__).resolve().parents[1]
A, B, C = (c * 40 for c in "abc")


def specimen():
    raw = b"print('exact tested bytes')\r\n"
    return {"schema_version": 1, "repository": l1.REPO, "task": "fixture-original-independent-qa", "base": A,
            "prior_head": B, "pr": 774, "branch": "fix/hp-existing-pr", "source_sha256": "1" * 64,
            "patch_sha256": "2" * 64, "qa_result_sha256": "3" * 64, "contract_sha256": "4" * 64,
            "commit_time": 1797217200,
            "entries": {"source.py": {"mode": "100644", "blob": l1.git_oid("blob", raw), "sha256": sha(raw)}}}


class Ports:
    mock_effects = True
    def __init__(self, candidate):
        self.c = candidate
        self.p = l1.promotion_plan(candidate)
        self.calls, self.effects = [], []
        self.live = {"repository": l1.REPO, "pr": candidate["pr"], "branch": candidate["branch"],
                     "head": candidate["prior_head"], "base": candidate["base"], "main": candidate["base"],
                     "author": "tlyoon", "merged": False, "merge": None}
        self.qa = self.review = self.auth = self.protected = True
        self.ci, self.peer, self.fault = "success", True, None
        self.next_task, self.dispatched = "fixture-distinct-successor", False

    def verify_candidate(self, c, p):
        self.calls.append("verify-original-qa")
        return l1.row("VERIFIED" if self.qa else "ENGINEERING_DEFECT", "FIXTURE_ORIGINAL_QA" if self.qa else "STALE_QA_OR_SOURCE_PIN")
    def reconcile_prior(self, c, p):
        self.calls.append("reconcile-original")
        return l1.row("UNCERTAIN_EFFECT" if self.fault == "prior" else "VERIFIED", "FIXTURE_ORIGINAL_EFFECTS")
    def snapshot(self, c, p):
        self.calls.append("snapshot")
        return copy.deepcopy(self.live)
    def source_review(self, c, p):
        self.calls.append("source-review")
        return l1.row("VERIFIED" if self.review else "MISSING_PERMISSION", "FIXTURE_SOURCE_REVIEW")
    def authorize(self, stage, c, p):
        self.calls.append("authority-" + stage)
        if self.fault == "advance-during-authority":
            self.live["main"] = C
        return l1.row("VERIFIED" if self.auth else "MISSING_PERMISSION", "FIXTURE_AUTHORITY", stage=stage)
    def publish(self, c, p):
        self.effects.append("push")
        if self.fault == "push-before":
            raise TimeoutError("lost original push before acknowledgement")
        self.live["head"] = p["head"]
        if self.fault == "push-after":
            raise TimeoutError("lost original push acknowledgement")
    def verify_published(self, c, p, snap):
        self.calls.append("verify-published-tree")
        l1.require(self.fault != "published-tree" and snap["head"] == p["head"], "FIXTURE_PUBLISHED_TREE_CHANGED")
    def exact_ci(self, c, p):
        self.calls.append("exact-ci")
        return l1.row({"success": "VERIFIED", "pending": "PENDING_CI", "fail": "ENGINEERING_DEFECT", "stale": "ENGINEERING_DEFECT"}[self.ci],
                      "FIXTURE_EXACT_CI_" + self.ci.upper(), head=p["head"], base=c["base"])
    def merge_review(self, c, p, ci):
        self.calls.append("peer-merge-review")
        return l1.row("VERIFIED" if self.peer else "MISSING_PERMISSION", "FIXTURE_PEER_REVIEW" if self.peer else "ONE_COLLABORATOR_REQUIRES_REAL_REVIEW_OR_SEPARATE_MAW_OWNER_DECISION")
    def protection(self, c, p):
        self.calls.append("server-protection")
        return l1.row("VERIFIED" if self.protected else "MISSING_PERMISSION", "FIXTURE_PROTECTION")
    def merge(self, c, p, ci):
        self.effects.append("merge")
        if self.fault == "merge-before":
            raise TimeoutError("lost original merge outcome")
        self.live.update(merged=True, merge=C, main=C)
        if self.fault == "merge-after":
            raise TimeoutError("lost merge acknowledgement")
    def verify_merged(self, c, p, snap):
        self.calls.append("read-actual-merged-tree")
        l1.require(self.fault != "merged-tree", "FIXTURE_MERGED_TREE_DIFFERS")
        return l1.row("VERIFIED", "FIXTURE_PROTECTED_MERGED_TREE", merge=C, tree=p["tree"], owner_refreshed=False)
    def stage_successor(self, c, p, merged):
        self.calls.append("stage-successor")
        return l1.row("VERIFIED", "FIXTURE_DISTINCT_STAGED_SUCCESSOR", task=self.next_task, dispatched=self.dispatched)


class IntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.c = specimen()
        self.ports = Ports(self.c)
    def run_engine(self, **kwargs):
        return l1.Integration(self.root, self.c, self.ports).run(**kwargs)

    def test_normal_finite_source_promotion_merge_readback_and_distinct_stage(self):
        out = self.run_engine()
        self.assertEqual(out["state"], "VERIFIED")
        self.assertTrue(out["protected_integrated"])
        self.assertFalse(out["owner_refreshed"] or out["cycle_closed"] or out["dispatched"])
        self.assertEqual(self.ports.effects, ["push", "merge"])
        self.assertLess(self.ports.calls.index("exact-ci"), self.ports.calls.index("peer-merge-review"))
        self.assertIn("read-actual-merged-tree", self.ports.calls)

    def test_one_collaborator_does_not_block_eligible_promotion_or_ci(self):
        self.ports.peer = False
        out = self.run_engine()
        self.assertEqual((out["stage"], out["state"]), ("PR_REVIEW", "MISSING_PERMISSION"))
        self.assertEqual(self.ports.effects, ["push"])
        self.assertIn("exact-ci", self.ports.calls)
        self.assertFalse(out["protected_integrated"])

    def test_unchanged_ticks_are_finite_and_do_not_repeat_effects_or_grow_journal(self):
        self.ports.peer = False
        self.run_engine()
        count = len(list(self.root.glob("handoff_*.json")))
        for _ in range(96):
            out = self.run_engine()
            self.assertEqual(out["state"], "MISSING_PERMISSION")
        self.assertEqual(len(list(self.root.glob("handoff_*.json"))), count)
        self.assertEqual(self.ports.effects, ["push"])

    def test_original_qa_rejection_never_publishes_or_reruns_tests(self):
        self.ports.qa = False
        self.assertEqual(self.run_engine()["state"], "ENGINEERING_DEFECT")
        self.assertEqual(self.ports.effects, [])
        self.assertEqual(self.ports.calls, ["verify-original-qa"])

    def test_unreconciled_prior_intent_holds_before_source_review(self):
        self.ports.fault = "prior"
        self.assertEqual(self.run_engine()["state"], "UNCERTAIN_EFFECT")
        self.assertNotIn("source-review", self.ports.calls)

    def test_old_head_base_main_and_authority_races_do_not_mutate(self):
        for fault in ("head", "base", "main", "advance-during-authority"):
            with self.subTest(fault=fault), tempfile.TemporaryDirectory() as folder:
                ports = Ports(self.c)
                if fault.startswith("advance"):
                    ports.fault = fault
                else:
                    ports.live[fault] = C
                out = l1.Integration(Path(folder), self.c, ports).run()
                self.assertEqual(out["state"], "ENGINEERING_DEFECT")
                self.assertEqual(ports.effects, [])

    def test_missing_source_review_authority_and_server_rule_have_typed_holds(self):
        for attribute, stage, effects in (("review", "SOURCE_REVIEW", []), ("auth", "PROMOTE_TESTED_SOURCE", []),
                                          ("protected", "PROTECTED_MERGE", ["push"])):
            with self.subTest(attribute=attribute), tempfile.TemporaryDirectory() as folder:
                ports = Ports(self.c)
                setattr(ports, attribute, False)
                out = l1.Integration(Path(folder), self.c, ports).run()
                self.assertEqual((out["stage"], out["state"]), (stage, "MISSING_PERMISSION"))
                self.assertEqual(ports.effects, effects)

    def test_pending_failed_and_stale_ci_preserve_promotion_without_merge(self):
        for value, state in (("pending", "PENDING_CI"), ("fail", "ENGINEERING_DEFECT"), ("stale", "ENGINEERING_DEFECT")):
            with self.subTest(ci=value), tempfile.TemporaryDirectory() as folder:
                ports = Ports(self.c)
                ports.ci = value
                out = l1.Integration(Path(folder), self.c, ports).run()
                self.assertEqual((out["stage"], out["state"]), ("EXACT_CI", state))
                self.assertEqual(ports.effects, ["push"])
                self.assertNotIn("peer-merge-review", ports.calls)

    def test_uncertain_push_and_merge_reconcile_without_replay(self):
        for fault in ("push-before", "push-after", "merge-before", "merge-after"):
            with self.subTest(fault=fault), tempfile.TemporaryDirectory() as folder:
                ports = Ports(self.c)
                ports.fault = fault
                first = l1.Integration(Path(folder), self.c, ports).run()
                before = ports.effects[:]
                second = l1.Integration(Path(folder), self.c, ports).run()
                self.assertEqual(ports.effects, before)
                expected = "UNCERTAIN_EFFECT" if fault.endswith("before") else "VERIFIED"
                self.assertEqual(first["state"], expected)
                self.assertEqual(second["state"], expected)
                chain = l1.Journal(Path(folder), self.c).chain
                self.assertTrue(any("lost original" in r["evidence"].get("detail", "") or "lost merge" in r["evidence"].get("detail", "") for _, _, r in chain))

    def test_actual_published_and_merged_tree_mismatch_never_passes(self):
        for fault in ("published-tree", "merged-tree"):
            with self.subTest(fault=fault), tempfile.TemporaryDirectory() as folder:
                ports = Ports(self.c)
                ports.fault = fault
                out = l1.Integration(Path(folder), self.c, ports).run()
                self.assertEqual(out["state"], "UNCERTAIN_EFFECT")
                self.assertFalse(out["protected_integrated"])

    def test_same_successor_and_fabricated_dispatch_are_rejected(self):
        for fault in ("same", "start"):
            with self.subTest(fault=fault), tempfile.TemporaryDirectory() as folder:
                ports = Ports(self.c)
                if fault == "same":
                    ports.next_task = self.c["task"]
                else:
                    ports.dispatched = True
                self.assertEqual(l1.Integration(Path(folder), self.c, ports).run()["state"], "UNCERTAIN_EFFECT")

    def test_bounded_stage_entry_uses_same_original_intent(self):
        self.assertEqual(self.run_engine(until="PROMOTE_TESTED_SOURCE")["stage"], "PROMOTE_TESTED_SOURCE")
        self.assertEqual(self.ports.effects, ["push"])
        self.assertEqual(self.run_engine(until="EXACT_CI")["stage"], "EXACT_CI")
        self.assertEqual(self.run_engine(until="PR_REVIEW")["stage"], "PR_REVIEW")
        self.assertEqual(self.run_engine(until="PROTECTED_MERGE")["state"], "VERIFIED")
        self.assertEqual(self.ports.effects, ["push", "merge"])

    def test_sha_named_handoff_tamper_missing_parent_and_candidate_change_rejected(self):
        self.ports.peer = False
        self.run_engine()
        old = list(self.root.glob("handoff_*.json"))[0]
        raw = old.read_bytes()
        old.write_bytes(raw + b" ")
        with self.assertRaisesRegex(ContinuityHold, "HASH_CHANGED"):
            l1.Journal(self.root, self.c)
        old.write_bytes(raw)
        changed = copy.deepcopy(self.c)
        changed["qa_result_sha256"] = "f" * 64
        with self.assertRaisesRegex(ContinuityHold, "WRONG_CANDIDATE"):
            l1.Journal(self.root, changed)
        wrapped = json.loads(raw)
        wrapped["record"]["sequence"] = 100
        mutated = json.dumps(wrapped).encode()
        old.unlink()
        (self.root / ("handoff_" + sha(mutated) + ".json")).write_bytes(mutated)
        with self.assertRaisesRegex(ContinuityHold, "FORK_OR_MISSING_PARENT"):
            l1.Journal(self.root, self.c)

    def test_l2_is_not_imported_or_installed_by_source_integration(self):
        import builtins
        original = builtins.__import__
        def allowed(name, *args, **kwargs):
            if "development_hp_native_adapter" in name or "development_portable_scheduler" in name:
                raise AssertionError("Live L2 is unavailable")
            return original(name, *args, **kwargs)
        with patch("builtins.__import__", side_effect=allowed):
            self.assertEqual(self.run_engine()["state"], "VERIFIED")


class TreeAndRouteTests(unittest.TestCase):
    def test_raw_tree_and_commit_are_deterministic_and_line_ending_sensitive(self):
        candidate = specimen()
        first = l1.promotion_plan(candidate)
        self.assertEqual(first, l1.promotion_plan(copy.deepcopy(candidate)))
        changed = copy.deepcopy(candidate)
        raw = b"print('exact tested bytes')\n"
        changed["entries"]["source.py"].update(blob=l1.git_oid("blob", raw), sha256=sha(raw))
        self.assertNotEqual(first["tree"], l1.promotion_plan(changed)["tree"])
        self.assertEqual(l1.git_oid("commit", first["commit_raw"].encode()), first["head"])

    def test_tree_matches_real_local_git_objects_without_a_commit_or_push(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            def git(*args, data=None):
                out = subprocess.run(["git", "-C", str(root), *args], input=data, capture_output=True,
                                     check=True, creationflags=subprocess.CREATE_NO_WINDOW)
                return out.stdout.decode().strip()
            git("init", "--quiet")
            entries = {}
            for name, raw, mode in (("a/b.py", b"b\r\n", "100644"), ("a.c", b"c\n", "100755"), ("vendor/MIT lisence.txt", b"license\n", "100644"), ("z.py", b"z\n", "100644")):
                oid = git("hash-object", "-w", "--stdin", data=raw)
                entries[name] = {"mode": mode, "blob": oid, "sha256": sha(raw)}
            expected, objects = l1.tree_objects(entries)
            for oid, raw in objects:
                self.assertEqual(git("hash-object", "-w", "-t", "tree", "--stdin", data=raw), oid)
            self.assertIn("a.c", git("ls-tree", "-r", expected))
            self.assertEqual(len(git("ls-tree", "-r", expected).splitlines()), 4)

    def test_path_mode_symlink_case_and_old_identity_falsification(self):
        for fault in ("../escape", "a/../escape", "a//b", ".git/config", "file.", "mode", "case", "base", "source", "qa"):
            with self.subTest(fault=fault):
                c = specimen()
                if fault == "mode":
                    c["entries"]["source.py"]["mode"] = "120000"
                elif fault == "case":
                    c["entries"]["SOURCE.py"] = c["entries"]["source.py"]
                elif fault in ("base", "source", "qa"):
                    c[{"base": "base", "source": "source_sha256", "qa": "qa_result_sha256"}[fault]] = "old"
                else:
                    c["entries"][fault] = c["entries"].pop("source.py")
                with self.assertRaises(ValueError):
                    l1.promotion_plan(c)

    def test_real_peer_review_requires_exact_head_non_author_and_write_authority(self):
        good = {"id": 1, "state": "APPROVED", "commit_id": B, "user": {"login": "peer", "type": "User"}}
        result = l1.peer_review([good], head=B, author="tlyoon", permission=lambda _: "write")
        self.assertEqual(result["state"], "VERIFIED")
        for fault in ("self", "bot", "old", "reader", "dismissed", "changes"):
            with self.subTest(fault=fault):
                item = copy.deepcopy(good)
                if fault == "self": item["user"]["login"] = "tlyoon"
                if fault == "bot": item["user"]["type"] = "Bot"
                if fault == "old": item["commit_id"] = A
                reviews = [item]
                if fault in ("dismissed", "changes"):
                    reviews.append({**item, "id": 2, "state": "DISMISSED" if fault == "dismissed" else "CHANGES_REQUESTED"})
                out = l1.peer_review(reviews, head=B, author="tlyoon", permission=lambda _: "read" if fault == "reader" else "admin")
                self.assertEqual(out["state"], "MISSING_PERMISSION")

    def test_bosla_and_self_issued_owner_alternative_never_authorize_maw(self):
        for policy in ({}, {"repository": "tlyoon/brilliant.org-style-learning-apps", "id": "MAW_OWNER_TECHNICAL_INTEGRATION_V1", "adopted": True}):
            out = l1.proposed_owner_route(policy, {}, {}, verify_original=lambda *args: True, current=10, sensitive=False)
            self.assertEqual(out["reason"], "MAW_OWNER_ALTERNATIVE_NOT_ADOPTED")
        self.assertFalse(l1.load_policy(ROOT)["owner_alternative_adopted"])

    def test_separately_adopted_owner_route_fixture_is_exact_bounded_and_revocable(self):
        policy = {"repository": l1.REPO, "id": "MAW_OWNER_TECHNICAL_INTEGRATION_V1", "adopted": True,
                  "allowed_paths": ["tests/test_calculation.py"], "max_files": 2, "max_changed_lines": 100}
        binding = {"task": "exact", "pr": 774, "head": B, "base": A, "tree": C, "source_sha256": "1" * 64,
                   "patch_sha256": "2" * 64, "qa_result_sha256": "3" * 64, "ci_sha256": "4" * 64, "paths": ["tests/test_calculation.py"], "changed_lines": 40}
        approval = {**{k: v for k, v in binding.items() if k != "changed_lines"}, "repository": l1.REPO, "owner": "tlyoon", "route": "OWNER_EXACT_HEAD", "issued": 1, "expires": 20, "revoked": False}
        def validate(item, *, current=10, sensitive=True, authentic=True):
            return l1.proposed_owner_route(policy, item, binding, current=current, sensitive=sensitive,
                verify_original=lambda kind, value, bound: authentic and value is (policy if kind == "policy" else item))
        self.assertEqual(validate(approval)["state"], "VERIFIED")
        self.assertEqual(validate(approval, authentic=False)["state"], "MISSING_PERMISSION")
        self.assertEqual(validate(approval, current=20)["state"], "MISSING_PERMISSION")
        for field, value in (("head", A), ("base", B), ("tree", B), ("paths", ["other.py"]), ("revoked", True), ("owner", "model"), ("expires", 99999)):
            with self.subTest(field=field):
                self.assertEqual(validate({**approval, field: value})["state"], "MISSING_PERMISSION")
        bounded = {**approval, "route": "OWNER_BOUNDED_MAINTENANCE"}
        self.assertEqual(validate(bounded)["reason"], "TRUST_BOUNDARY_EXCLUDED_FROM_DELEGATION")
        self.assertEqual(validate(bounded, sensitive=False)["state"], "VERIFIED")
        binding["changed_lines"] = 101
        self.assertEqual(validate(bounded, sensitive=False)["reason"], "BOUNDED_OWNER_ROUTE_DIFF_OR_PATH_LIMIT")

    def test_native_authority_default_is_not_an_approval_flag_or_json(self):
        authority = native.NativeAuthority()
        with patch.object(authority, "owner", side_effect=AssertionError("no native effect in inspection")):
            self.assertEqual(authority.confirm("PROMOTE_TESTED_SOURCE", "f" * 64)["state"], "MISSING_PERMISSION")
        authority = native.NativeAuthority(apply=True)
        with patch.object(authority, "owner", side_effect=ContinuityHold("RESTRICTED_AUTHOR_CANNOT_BECOME_OWNER")), patch.object(native, "output", side_effect=AssertionError("no API")):
            with self.assertRaisesRegex(ContinuityHold, "RESTRICTED_AUTHOR"):
                authority.confirm("PROTECTED_MERGE", "f" * 64)

    def test_bootstrap_normal_path_exposes_publication_before_peer_review(self):
        from selenium_pipeline import development_hp_bootstrap_continuation_v1 as bootstrap
        self.assertLess(bootstrap.STAGES.index("PROMOTE_TESTED_SOURCE"), bootstrap.STAGES.index("EXACT_CI"))
        self.assertLess(bootstrap.STAGES.index("EXACT_CI"), bootstrap.STAGES.index("PR_REVIEW"))
        self.assertLess(bootstrap.STAGES.index("MERGED_FILES"), bootstrap.STAGES.index("OWNER_PREPARATION"))
        self.assertIn("STAGE_SUCCESSOR", bootstrap.STAGES)


class NativePortTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.c, self.p = specimen(), l1.promotion_plan(specimen())
        self.ports = native.NativePorts(self.root, {}, {}, self.root)

    def test_published_raw_tree_parent_and_head_are_all_verified(self):
        snap = {"head": self.p["head"], "base": A, "main": A}
        commit = {"sha": self.p["head"], "tree": {"sha": self.p["tree"]}, "parents": [{"sha": B}]}
        with patch.object(native, "github", return_value=commit):
            self.ports.verify_published(self.c, self.p, snap)
        for key in ("head", "base", "main", "tree", "parent"):
            with self.subTest(fault=key):
                changed, actual = copy.deepcopy(snap), copy.deepcopy(commit)
                if key in changed: changed[key] = C
                elif key == "tree": actual["tree"]["sha"] = C
                else: actual["parents"][0]["sha"] = C
                with patch.object(native, "github", return_value=actual), self.assertRaises(ValueError):
                    self.ports.verify_published(self.c, self.p, changed)

    def test_native_ci_checks_original_run_base_and_fallback_checkout_proof(self):
        from selenium_pipeline import development_ci_gated_merge_v1 as ci
        from selenium_pipeline import development_zenbook_owner_executor_v1 as release
        proof = {"head_sha": self.p["head"], "base_sha": A, "workflow_run_id": 12, "workflow_run_attempt": 2}
        run = {"pull_requests": [{"number": 774, "head": {"sha": self.p["head"]}, "base": {"sha": A, "ref": "main"}}]}
        with patch.object(ci, "inspect", return_value=proof), patch.object(native, "github", return_value=run):
            self.assertEqual(self.ports.exact_ci(self.c, self.p)["state"], "VERIFIED")
        with patch.object(ci, "inspect", return_value=proof), patch.object(native, "github", return_value={"pull_requests": []}), \
                patch.object(release, "_checkout_proof", return_value={"checkout": C}) as checkout:
            self.assertEqual(self.ports.exact_ci(self.c, self.p)["state"], "VERIFIED")
            self.assertEqual(checkout.call_args.args[:5], (12, 2, A, self.p["head"], self.p["tree"]))
        run["pull_requests"][0]["base"]["sha"] = C
        def fetch(path):
            if "actions/runs?" in path:
                return {"total_count": 1, "workflow_runs": [{"head_sha": self.p["head"], "workflow_id": 1, "id": 12, "run_attempt": 2, "status": "completed"}]}
            return run
        with patch.object(ci, "inspect", return_value=proof), patch.object(native, "github", side_effect=fetch):
            self.assertEqual(self.ports.exact_ci(self.c, self.p)["state"], "ENGINEERING_DEFECT")

    def test_full_protection_requires_strict_dual_checks_admins_and_no_force(self):
        good = {"required_status_checks": {"strict": True, "contexts": ["offline-regressions", "Full offline suite (Windows, Python 3.12)"]},
                "enforce_admins": {"enabled": True}, "allow_force_pushes": {"enabled": False}, "allow_deletions": {"enabled": False}}
        with patch.object(native, "github", return_value=good):
            self.assertEqual(self.ports.protection(self.c, self.p)["state"], "VERIFIED")
        with patch.object(native, "github", side_effect=PermissionError("403")):
            self.assertEqual(self.ports.protection(self.c, self.p)["state"], "MISSING_PERMISSION")
        for field in good:
            bad = copy.deepcopy(good)
            if field == "required_status_checks": bad[field]["strict"] = False
            else: bad[field]["enabled"] = not bad[field]["enabled"]
            with self.subTest(field=field), patch.object(native, "github", return_value=bad), self.assertRaises(ValueError):
                self.ports.protection(self.c, self.p)

    def test_native_merge_review_never_calls_unadopted_owner_route(self):
        snap = {"head": self.p["head"], "base": A, "main": A, "author": "tlyoon"}
        review = {"id": 1, "state": "APPROVED", "commit_id": self.p["head"], "user": {"login": "peer", "type": "User"}}
        def fetch(path):
            return [review] if "/reviews?" in path else {"permission": "write"}
        with patch.object(self.ports, "snapshot", return_value=snap), patch.object(native, "github", side_effect=fetch), \
                patch.object(l1, "proposed_owner_route", side_effect=AssertionError("Unadopted route must not run")):
            self.assertEqual(self.ports.merge_review(self.c, self.p, {})["state"], "VERIFIED")
        with patch.object(self.ports, "snapshot", return_value=snap), patch.object(native, "github", return_value=[]):
            self.assertEqual(self.ports.merge_review(self.c, self.p, {})["state"], "MISSING_PERMISSION")

    def test_native_successor_is_sha_bound_distinct_and_explicitly_not_dispatched(self):
        self.ports.successor = {"repository": l1.REPO, "task": "fixture-next", "required_predecessor_source_sha256": self.c["source_sha256"]}
        out = self.ports.stage_successor(self.c, self.p, {"merge": C})
        self.assertEqual(out["state"], "VERIFIED")
        self.assertFalse(out["dispatched"])
        self.ports.successor["required_predecessor_source_sha256"] = "f" * 64
        with self.assertRaisesRegex(ValueError, "SUCCESSOR_DEPENDENCY"):
            self.ports.stage_successor(self.c, self.p, {"merge": C})

    def test_native_candidate_original_qa_source_patch_and_raw_bytes_are_pinned(self):
        repo, state = self.root / "repo", self.root / "state"
        repo.mkdir(); state.mkdir()
        job = state / "fixture-qa"; job.mkdir()
        source = repo / "source.py"; source.write_bytes(b"original\r\n")
        patch_bytes = b"exact patch"
        frozen = {"head": A, "tree": C, "files": {"source.py": sha(source.read_bytes())}, "patch_sha256": sha(patch_bytes)}
        request = {"state_root": str(state), "task": "fixture-qa", "expected_source_sha256": sha(encode(frozen)), "base": A, "tests": ["tests/test_fixture.py"]}
        value = {"identity": {"source_sha256": request["expected_source_sha256"], "task": request["task"], "tests": request["tests"],
                             "independent": True, "allow_public": False, "target": None}, "status": "PASSED", "independent_native_execution": True,
                 "source_unchanged": True, "history": [{"attempt": 1}]}
        raw = encode(value); (job / "result.json").write_bytes(raw)
        from selenium_pipeline import development_hp_independent_qa_v1 as qa
        from selenium_pipeline.development_five_gates_v1 import CONTRACT_PATHS
        modes = {name: ("100644", A) for name in ("source.py", *CONTRACT_PATHS[:3])}
        def make(pin=sha(raw)):
            return native.candidate(repo, request, frozen, prior_head=B, pr=774, branch="fix/hp-existing-pr", qa_result_sha256=pin)
        with patch.object(qa, "source_binding", return_value=(frozen, patch_bytes)), patch.object(qa, "verify_result") as verify, \
                patch.object(qa, "verify_process", return_value={"terminal": {"terminal": {"exit_100ns": (1797217200 + 11644473600) * 10000000}}}), \
                patch.object(native, "base_entries", return_value=modes), patch.object(native, "_git", return_value=b"original protected contract"):
            candidate_ = make()
            self.assertEqual(candidate_["entries"]["source.py"]["sha256"], sha(b"original\r\n"))
            self.assertEqual(verify.call_count, 1)
            with self.assertRaisesRegex(ValueError, "QA_RESULT_PIN_CHANGED"):
                make("f" * 64)
            value["identity"]["source_sha256"] = "e" * 64
            changed = encode(value); (job / "result.json").write_bytes(changed)
            with self.assertRaisesRegex(ValueError, "ORIGINAL_INDEPENDENT_QA_REQUIRED"):
                make(sha(changed))
            value["identity"]["source_sha256"] = request["expected_source_sha256"]
            (job / "result.json").write_bytes(raw)
            source.write_bytes(b"different\n")
            with self.assertRaisesRegex(ValueError, "FROZEN_RAW_BLOB_CHANGED"):
                make()

    def test_existing_integrator_push_primitive_keeps_exact_remote_and_no_force(self):
        from scripts import verified_git_integration_v1 as git
        reply = type("Reply", (), {"stdout": git.EXPECTED_URL + "\n"})()
        with patch.object(git, "ancestor", return_value=True), patch.object(git, "git", return_value=reply), \
                patch.object(git, "_push_advertised_head") as push:
            git.push_frozen_update(self.root, self.root / "intent.json", "fix/hp-existing-pr", B, C)
            self.assertEqual(push.call_args.args[-1], "origin")
            for branch in ("main", "microgen-task-claims/task", "fix/../bad", "fix//bad", "fix/a.lock"):
                with self.subTest(branch=branch), self.assertRaises(git.Held):
                    git.push_frozen_update(self.root, self.root / "intent.json", branch, B, C)
            self.assertEqual(push.call_count, 1)

    def test_native_parent_cache_reconciliation_is_exact_read_only_and_finite(self):
        for missing in (False, True):
            calls = []
            def git(repo, *args, **kwargs):
                calls.append(args)
                if args == ("remote",): return b"origin\n"
                if args == ("remote", "get-url", "origin"): return b"https://github.com/tlyoon/MicroGen_AI_Web.git\n"
                if args[0] == "cat-file" and missing and sum(r[0] == "cat-file" for r in calls) == 1:
                    raise ValueError("object not cached")
                return b""
            with self.subTest(missing=missing), patch.object(native, "_git", side_effect=git):
                self.assertEqual(self.ports.ensure_parent_cache(self.c), "origin")
                self.assertEqual(sum(r[0] == "fetch" for r in calls), int(missing))
                self.assertIn(("merge-base", "--is-ancestor", A, B), calls)
                if missing:
                    self.assertIn(("fetch", "--no-tags", "--no-write-fetch-head", "--no-recurse-submodules", "origin", B), calls)
        with patch.object(native, "_git", side_effect=[b"origin\n", b"https://example.invalid/wrong.git\n"]) as call:
            with self.assertRaisesRegex(ValueError, "EXACT_LOCAL_REMOTE_REQUIRED"):
                self.ports.ensure_parent_cache(self.c)
            self.assertEqual(call.call_count, 2)

    def test_original_trusted_verifier_rejects_modified_source_without_remote_fixture_setup(self):
        from scripts import verified_git_integration_v1 as git
        import shutil
        repo = self.root / "proof"
        package = repo / "selenium_pipeline"
        package.mkdir(parents=True)
        for name in (*git.PROOF_SOURCES,):
            shutil.copyfile(ROOT / "selenium_pipeline" / (name + ".py"), package / (name + ".py"))
        shutil.copyfile(ROOT / git.REGISTRY, repo / git.REGISTRY)
        git._trusted_package_import(repo)
        (package / "recovery_registry.py").write_text("raise RuntimeError('uncertified source')\n", encoding="utf8")
        with self.assertRaisesRegex(git.Held, "Proof module source pin changed: recovery_registry"):
            git._trusted_package_import(repo)

    def test_bootstrap_invokes_real_l1_path_without_l2_ports(self):
        from selenium_pipeline import development_hp_bootstrap_continuation_v1 as bootstrap
        options = {"root": str(self.root), "prior_head": B, "qa_result_sha256": "3" * 64, "apply": False}
        ports = bootstrap.CandidatePorts(self.root, {}, {}, pr=774, integration=options)
        ports.fetch = lambda _: {"head": {"ref": "fix/hp-existing-pr"}}
        fixture = Ports(self.c)
        fixture.manifest = fixture.release_proof = None
        with patch.object(native, "candidate", return_value=self.c), patch.object(native, "NativePorts", return_value=fixture):
            result = ports.step("PROMOTE_TESTED_SOURCE")
            self.assertEqual(result["state"], "VERIFIED")
            self.assertEqual(fixture.effects, ["push"])


if __name__ == "__main__":
    unittest.main()
