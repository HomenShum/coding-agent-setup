"""Disposable Git landing proof; never accepts a real repository, ref or remote.

Role labels and locally pinned receipts model an authority boundary. They are
not authenticated identities, production approval, a hosted merge queue, or CI.
"""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from git_safety import clean_git_environment, effective_graft_error
from outcome_review import digest, encoded

ROSTER = {
    "feature": ("feature-builder", "feature-reviewer", "feature.txt"),
    "performance": ("performance-builder", "performance-reviewer", "performance.txt"),
    "core": ("core-builder", "core-reviewer", "core.txt"),
}
TARGET = "refs/heads/landing-fixture"
ZERO = "0" * 40


@dataclass(frozen=True)
class Candidate:
    lane: str
    builder: str
    base: str
    oid: str


class LandingFixture:
    """One candidate per CAS; no configurable repo, target, remote or live CLI."""
    def __init__(self):
        self.temp = tempfile.TemporaryDirectory(prefix="landing-fixture-")
        self.root = Path(self.temp.name).resolve(strict=True)
        self.pins = {}
        self.serial = 0
        self.git("init", "--bare", "--object-format=sha1", "--template=", ".")
        blob = self.git("hash-object", "-w", "--stdin", data=b"baseline\n")
        tree = self.git("mktree", data=f"100644 blob {blob}\tbaseline.txt\n".encode())
        base = self.git("commit-tree", tree, "-m", "fixture baseline")
        self.git("update-ref", "--no-deref", TARGET, base, ZERO)

    def close(self):
        self.temp.cleanup()

    def git(self, *args, data=None, raw=False):
        # Fixture-local only, no inherited Git routing, system/global config,
        # remote, hooks or interactive authentication. Commands have tiny inputs.
        env = dict(clean_git_environment(), GIT_CONFIG_NOSYSTEM="1",
                   GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT="0",
                   GIT_AUTHOR_DATE="2000-01-01T00:00:00Z",
                   GIT_COMMITTER_DATE="2000-01-01T00:00:00Z")
        done = subprocess.run(
            ["git", "-c", "user.name=Fixture Actor", "-c", "user.email=fixture@example.invalid", *args],
            cwd=self.root, env=env, input=data, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, timeout=10, check=False,
        )
        if done.returncode:
            raise ValueError(f"Git fixture command failed: {args[0]} ({done.returncode}): {done.stderr.decode('utf-8', 'replace')[:400].strip()}")
        return done.stdout if raw else done.stdout.decode("utf-8").strip()

    @staticmethod
    def validate_ids(*oids):
        if not all(type(x) is str and re.fullmatch(r"[0-9a-f]{40}", x) for x in oids):
            raise ValueError("full exact fixture commit IDs required")

    def head(self):
        return self.git("rev-parse", "--verify", TARGET)

    def build(self, lane, *, base=None, good=True, mixed_core=False, mode="100644"):
        builder, _, path = ROSTER[lane]
        base = base or self.head()
        self.validate_ids(base)
        entries = dict((line.split("\t", 1)[1], line) for line in self.git("ls-tree", base).splitlines())
        files = {path: f"{lane} result\n" if good else "wrong result\n"}
        if mixed_core:
            files["core.txt"] = "core result\n"
        for filename, value in files.items():
            blob = self.git("hash-object", "-w", "--stdin", data=value.encode())
            entries[filename] = f"{mode if filename == path else '100644'} blob {blob}\t{filename}"
        tree = self.git("mktree", data=("\n".join(entries[k] for k in sorted(entries))+"\n").encode())
        self.serial += 1
        oid = self.git("commit-tree", tree, "-p", base, "-m", f"{lane} candidate {self.serial}")
        # Unique candidate ref; the candidate builder never touches the queue ref.
        self.git("update-ref", "--no-deref", f"refs/heads/{lane}-candidate-{self.serial}", oid, ZERO)
        return Candidate(lane, builder, base, oid)

    def inspect(self, c, reviewer):
        self.validate_ids(c.base, c.oid)
        if c.lane not in ROSTER:
            raise ValueError("unknown lane")
        builder, assigned_reviewer, path = ROSTER[c.lane]
        if c.builder != builder or reviewer != assigned_reviewer or reviewer == c.builder:
            raise ValueError("separate assigned builder and reviewer required")
        if effective_graft_error(self.root, repository_required=True):
            raise ValueError("unsafe Git ancestry")
        if self.git("cat-file", "-t", c.oid) != "commit" or self.git("cat-file", "-t", c.base) != "commit":
            raise ValueError("exact commit objects required")
        parents = self.git("rev-list", "--parents", "-n", "1", c.oid).split()
        paths = self.git("diff-tree", "--no-commit-id", "--name-only", "-r", c.base, c.oid).splitlines()
        value = self.git("show", f"{c.oid}:{path}", raw=True)
        entry = self.git("ls-tree", c.oid, "--", path)
        regular_mode = re.fullmatch(r"100644 blob [0-9a-f]{40}\t" + re.escape(path), entry) is not None
        checks = {
            "direct_parent": parents == [c.oid, c.base],
            "isolated_scope": paths == [path],
            "fixture_content": value == f"{c.lane} result\n".encode(),
            "regular_file_mode": regular_mode,
        }
        return {
            "schema": 1, "base": c.base, "candidate": c.oid, "lane": c.lane,
            "builder": c.builder, "reviewer": reviewer,
            "observed": {"parents": parents, "changed_paths": paths, "content_sha256": hashlib.sha256(value).hexdigest(), "tree_entry": entry},
            "checks": checks, "verdict": "PASS" if all(checks.values()) else "FAIL",
        }

    def review(self, c, reviewer):
        # The fixture's independent review channel retains the receipt digest
        # separately from the candidate-submitted payload. Bind to exact base and SHA.
        receipt = self.inspect(c, reviewer)
        self.pins[(c.base, c.oid)] = digest(receipt)
        return receipt

    def validate_landing(self, c, receipt, actor):
        if actor != "coordinator" or type(c) is not Candidate:
            raise ValueError("sole fixture coordinator lands one candidate")
        self.validate_ids(c.base, c.oid)
        if (type(receipt) is not dict or type(receipt.get("schema")) is not int
                or self.pins.get((c.base, c.oid)) != digest(receipt)):
            raise ValueError("missing or stale exact review pin")
        observed = self.inspect(c, receipt.get("reviewer"))
        if receipt != observed or receipt["verdict"] != "PASS":
            raise ValueError("failed or mismatched reviewed evidence")

    def land(self, c, receipt, *, actor, barrier=None):
        self.validate_landing(c, receipt, actor)
        # The barrier deliberately forces two valid concurrent queue attempts to
        # reach the real CAS; it is a fixture-only synchronization control.
        if barrier is not None:
            barrier.wait(timeout=10)
        self.git("update-ref", "--no-deref", TARGET, c.oid, c.base)
        return c.oid


    def request_envelope(self, request_id, c, receipt, actor):
        if actor != "coordinator" or type(c) is not Candidate:
            raise ValueError("sole fixture coordinator lands one candidate")
        self.validate_ids(c.base, c.oid)
        if type(request_id) is not str or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", request_id):
            raise ValueError("invalid fixture request ID")
        return f"refs/landing-fixture-receipts/{request_id}", encoded({
            "schema": 1, "scope": "disposable-fixture", "request_id": request_id,
            "base": c.base, "candidate": c.oid, "lane": c.lane,
            "builder": c.builder, "review_sha256": digest(receipt),
        })

    def reconcile(self, request_id, c, receipt, *, actor):
        ref, envelope = self.request_envelope(request_id, c, receipt, actor)
        found = self.git("for-each-ref", "--format=%(refname) %(objectname)", ref)
        if not found:
            return {"status": "NOT_RECORDED", "current_head": self.head()}
        fields = found.split()
        if len(fields) != 2 or fields[0] != ref:
            raise ValueError("ambiguous fixture marker")
        self.validate_ids(fields[1])
        if self.git("cat-file", "blob", fields[1], raw=True) != envelope:
            raise ValueError("request ID already recorded with different envelope")
        return {"status": "RECORDED", "landed": c.oid, "current_head": self.head()}

    def land_request(self, request_id, c, receipt, *, actor, barrier=None, interrupt=False):
        ref, envelope = self.request_envelope(request_id, c, receipt, actor)
        previous = self.reconcile(request_id, c, receipt, actor=actor)
        if previous["status"] == "RECORDED":
            return previous
        self.validate_landing(c, receipt, actor)
        marker = self.git("hash-object", "-w", "--stdin", data=envelope)
        if barrier is not None:
            barrier.wait(timeout=10)
        transaction = (f"start\nupdate {TARGET} {c.oid} {c.base}\ncreate {ref} {marker}\nprepare\ncommit\n").encode()
        try:
            self.git("update-ref", "--stdin", "--no-deref", data=transaction)
        except (ValueError, subprocess.TimeoutExpired):
            recorded = self.reconcile(request_id, c, receipt, actor=actor)
            if recorded["status"] == "RECORDED":
                return recorded
            raise
        if interrupt:
            raise RuntimeError("fixture interruption after transaction returned success")
        recorded = self.reconcile(request_id, c, receipt, actor=actor)
        if recorded["status"] != "RECORDED":
            raise ValueError("transaction response lacks durable marker")
        return recorded


class LandingQueueScenarios(unittest.TestCase):
    def setUp(self):
        self.q = LandingFixture()
        self.addCleanup(self.q.close)
        self.base = self.q.head()

    def review(self, c):
        return self.q.review(c, ROSTER[c.lane][1])

    def land(self, c, receipt):
        return self.q.land(c, receipt, actor="coordinator")

    def held(self, c, receipt, pattern):
        before = self.q.head()
        with self.assertRaisesRegex(ValueError, pattern):
            self.land(c, receipt)
        self.assertEqual(before, self.q.head())

    def test_isolated_candidate_requires_review_and_only_coordinator_lands(self):
        feature = self.q.build("feature")
        performance = self.q.build("performance")
        self.assertNotEqual(feature.oid, performance.oid)
        self.assertEqual(self.base, self.q.head())
        self.assertEqual("", self.q.git("remote", "-v"))
        self.held(feature, {}, "missing or stale")
        receipt = self.review(feature)
        self.assertEqual("PASS", receipt["verdict"])
        with self.assertRaisesRegex(ValueError, "sole fixture coordinator"):
            self.q.land(feature, receipt, actor=feature.builder)
        self.assertEqual(self.base, self.q.head())
        self.assertEqual(feature.oid, self.land(feature, receipt))
        self.assertEqual(feature.oid, self.q.head())

    def test_self_review_or_unassigned_reviewer_is_refused(self):
        c = self.q.build("feature")
        for reviewer in (c.builder, "performance-reviewer", "coordinator"):
            with self.subTest(reviewer=reviewer):
                with self.assertRaisesRegex(ValueError, "separate assigned"):
                    self.q.review(c, reviewer)
        self.held(c, {}, "missing or stale")

    def test_failed_actual_content_checks_cannot_be_rehashed_into_a_pass(self):
        c = self.q.build("performance", good=False)
        receipt = self.review(c)
        self.assertFalse(receipt["checks"]["fixture_content"])
        self.held(c, receipt, "failed or mismatched")
        forged = {**receipt, "checks": {**receipt["checks"], "fixture_content": True}, "verdict": "PASS"}
        self.held(c, forged, "missing or stale")
        # Even if the fixture pin itself is maliciously replaced, replay catches false test facts.
        self.q.pins[(c.base, c.oid)] = digest(forged)
        self.held(c, forged, "failed or mismatched")

    def test_missing_gate_and_wrong_reviewer_receipts_hold_even_if_rehashed(self):
        c = self.q.build("feature")
        receipt = self.review(c)
        missing = {**receipt, "checks": {"direct_parent": True, "isolated_scope": True}}
        self.q.pins[(c.base, c.oid)] = digest(missing)
        self.held(c, missing, "failed or mismatched")
        wrong = {**receipt, "reviewer": c.builder}
        self.q.pins[(c.base, c.oid)] = digest(wrong)
        self.held(c, wrong, "separate assigned")

    def test_amended_candidate_same_content_needs_fresh_exact_review(self):
        original = self.q.build("feature")
        receipt = self.review(original)
        amended = self.q.build("feature", base=self.base)
        self.assertNotEqual(original.oid, amended.oid)
        self.assertEqual(self.q.git("rev-parse", original.oid+"^{tree}"),
                         self.q.git("rev-parse", amended.oid+"^{tree}"))
        self.held(amended, receipt, "missing or stale")
        new_receipt = self.review(amended)
        self.assertEqual(amended.oid, self.land(amended, new_receipt))

    def test_claimed_base_must_be_exact_direct_parent(self):
        c = self.q.build("feature")
        other = self.q.build("performance")
        wrong = replace(c, base=other.oid)
        receipt = self.review(wrong)
        self.assertFalse(receipt["checks"]["direct_parent"])
        self.held(wrong, receipt, "failed or mismatched")

    def test_core_changes_are_isolated_and_batch_is_one_candidate(self):
        mix = self.q.build("feature", mixed_core=True)
        receipt = self.review(mix)
        self.assertFalse(receipt["checks"]["isolated_scope"])
        self.held(mix, receipt, "failed or mismatched")
        core = self.q.build("core")
        receipt = self.review(core)
        with self.assertRaisesRegex(ValueError, "one candidate"):
            self.q.land([core, mix], receipt, actor="coordinator")
        self.assertEqual(self.base, self.q.head())
        self.assertEqual(core.oid, self.land(core, receipt))


    def test_matching_symlink_blob_is_not_a_regular_file(self):
        c = self.q.build("feature", mode="120000")
        receipt = self.review(c)
        self.assertTrue(receipt["checks"]["fixture_content"])
        self.assertFalse(receipt["checks"]["regular_file_mode"])
        self.assertTrue(receipt["observed"]["tree_entry"].startswith("120000 blob "))
        self.held(c, receipt, "failed or mismatched")
        with self.assertRaisesRegex(ValueError, "failed or mismatched"):
            self.q.land_request("symlink", c, receipt, actor="coordinator")
        self.assertEqual("NOT_RECORDED", self.q.reconcile("symlink", c, receipt, actor="coordinator")["status"])

    def test_interruption_recovery_replays_marker_without_overwriting_new_head(self):
        first = self.q.build("feature")
        receipt = self.review(first)
        with self.assertRaisesRegex(RuntimeError, "after transaction"):
            self.q.land_request("first", first, receipt, actor="coordinator", interrupt=True)
        self.q.pins.clear()
        self.assertEqual({"status": "RECORDED", "landed": first.oid, "current_head": first.oid},
                         self.q.reconcile("first", first, receipt, actor="coordinator"))
        following = self.q.build("performance")
        next_receipt = self.review(following)
        self.q.land_request("next", following, next_receipt, actor="coordinator")
        replay = self.q.land_request("first", first, receipt, actor="coordinator")
        self.assertEqual({"status": "RECORDED", "landed": first.oid, "current_head": following.oid}, replay)
        self.assertEqual(following.oid, self.q.head())
        with self.assertRaisesRegex(ValueError, "different envelope"):
            self.q.land_request("first", following, next_receipt, actor="coordinator")
        self.assertEqual(following.oid, self.q.head())
        print(json.dumps({"scope": "disposable fixture only", "replayed": replay, "initial_marker": self.q.git("rev-parse", "refs/landing-fixture-receipts/first")}, sort_keys=True))

    def test_head_equality_without_marker_is_not_evidence_of_recorded_request(self):
        c = self.q.build("feature")
        receipt = self.review(c)
        self.land(c, receipt)
        self.assertEqual({"status": "NOT_RECORDED", "current_head": c.oid},
                         self.q.reconcile("unknown", c, receipt, actor="coordinator"))
        with self.assertRaisesRegex(ValueError, "update-ref"):
            self.q.land_request("unknown", c, receipt, actor="coordinator")
        self.assertEqual("NOT_RECORDED", self.q.reconcile("unknown", c, receipt, actor="coordinator")["status"])

    def test_two_request_transaction_competitors_cannot_leave_loser_marker(self):
        candidates = [self.q.build("feature"), self.q.build("performance")]
        receipts = [self.review(c) for c in candidates]
        barrier = threading.Barrier(2)
        def attempt(i):
            try:
                return self.q.land_request(f"request-{i}", candidates[i], receipts[i], actor="coordinator", barrier=barrier)
            except ValueError as error:
                return {"status": "REJECTED", "error": str(error)}
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(attempt, range(2)))
        self.assertEqual(1, sum(r["status"] == "RECORDED" for r in results), results)
        winner = next(i for i, r in enumerate(results) if r["status"] == "RECORDED")
        loser = 1 - winner
        self.assertIn("update-ref", results[loser]["error"])
        self.assertEqual(candidates[winner].oid, self.q.head())
        self.assertEqual("NOT_RECORDED", self.q.reconcile(f"request-{loser}", candidates[loser], receipts[loser], actor="coordinator")["status"])
        self.assertEqual([f"refs/landing-fixture-receipts/request-{winner}"], self.q.git("for-each-ref", "--format=%(refname)", "refs/landing-fixture-receipts/").splitlines())
        print(json.dumps({"scope": "disposable fixture only", "transaction_results": results}, sort_keys=True))

    def test_real_cas_competition_and_stale_loser_requires_new_base_and_review(self):
        candidates = [self.q.build("feature"), self.q.build("performance")]
        receipts = [self.review(c) for c in candidates]
        barrier = threading.Barrier(2)
        def attempt(i):
            try:
                return {"won": True, "oid": self.q.land(candidates[i], receipts[i], actor="coordinator", barrier=barrier)}
            except ValueError as error:
                return {"won": False, "error": str(error)}
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(attempt, range(2)))
        winners = [i for i, result in enumerate(results) if result["won"]]
        self.assertEqual(1, len(winners), results)
        loser = 1-winners[0]
        self.assertIn("update-ref", results[loser]["error"])
        first_head = self.q.head()
        self.assertEqual(candidates[winners[0]].oid, first_head)
        self.held(candidates[loser], receipts[loser], "update-ref")
        rebuilt = self.q.build(candidates[loser].lane, base=first_head)
        self.held(rebuilt, receipts[loser], "missing or stale")
        fresh = self.review(rebuilt)
        self.assertEqual(rebuilt.oid, self.land(rebuilt, fresh))
        self.assertEqual(rebuilt.oid, self.q.head())
        print(json.dumps({"scope":"disposable fixture only","expected_base":self.base,
                          "candidate_oids":[c.oid for c in candidates],
                          "review_pins":[digest(r) for r in receipts],
                          "concurrent_landing_results":results,"winning_head":first_head,
                          "rebuilt_candidate":rebuilt.oid,"fresh_review_pin":digest(fresh),
                          "final_head":self.q.head()},sort_keys=True))


if __name__ == "__main__":
    unittest.main()
