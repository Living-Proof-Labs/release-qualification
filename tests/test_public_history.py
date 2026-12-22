# SPDX-License-Identifier: Apache-2.0
"""Tests for tools/public_history.py and tools/workflow_history.py helpers.

These run in the base test environment, which has no released Results packages,
so they cover the validation, identity and failure paths with the external calls
mocked. The end-to-end qualification against the released tools is
tools/workflow_history.py (task public-history:qualify, and the
qualify-public-history workflow); a skipped test would fail Verify, which
requires zero skipped cases, so it is not repeated here as a skipped unit test.
"""

from __future__ import annotations

import json
import re
import shutil
import sys
import tempfile
import types
import unittest
from hashlib import sha256
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import public_history  # noqa: E402
import workflow_history  # noqa: E402

RUN_A = "01a28307-d921-7318-907d-1b117b2ceed0"
RUN_B = "01a2830a-6b73-7edc-9a25-3cbffda15e3a"
DIGEST = "a" * 64
REPO = "Living-Proof-Labs/release-qualification"


def row(artifact: int = 1, run: str = RUN_A, digest: str = DIGEST) -> dict:
    return {"artifact_id": artifact, "run_id": run, "manifest_sha256": digest}


class ApprovedRowsTests(unittest.TestCase):
    def _load(self, value: object) -> list[dict]:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "approved.json"
            path.write_text(json.dumps(value), encoding="utf-8")
            return public_history.approved_rows(path)

    def test_accepts_one_to_twenty_well_formed_rows(self) -> None:
        self.assertEqual(self._load([row()]), [row()])
        rows = [row(i, f"01a28307-d921-7318-907d-1b117b2c{i:04x}") for i in range(1, 21)]
        self.assertEqual(len(self._load(rows)), 20)

    def test_rejects_bad_shapes(self) -> None:
        for value in ({}, "x", None, 3, [], [1], ["x"], [{}], [{"artifact_id": 1}],
                      [dict(row(), extra=1)], [{"artifact_id": 1, "run_id": RUN_A}]):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self._load(value)

    def test_rejects_more_than_twenty_rows(self) -> None:
        rows = [row(i, f"01a28307-d921-7318-907d-1b117b2c{i:04x}") for i in range(1, 22)]
        with self.assertRaises(ValueError):
            self._load(rows)

    def test_rejects_bad_artifact_ids(self) -> None:
        for artifact in (0, -1, "1", 1.0, True, None, [1]):
            with self.subTest(artifact=artifact), self.assertRaises(ValueError):
                self._load([row(artifact=artifact)])

    def test_rejects_bad_run_uuids(self) -> None:
        for run in ("not-a-uuid", RUN_A.upper(), RUN_A.replace("-", ""), "", 7, None, RUN_A + "0"):
            with self.subTest(run=run), self.assertRaises(ValueError):
                self._load([row(run=run)])

    def test_rejects_bad_digests(self) -> None:
        for digest in ("", "a" * 63, "a" * 65, "A" * 64, "g" * 64, 5, None, " " + "a" * 63):
            with self.subTest(digest=digest), self.assertRaises(ValueError):
                self._load([row(digest=digest)])

    def test_rejects_duplicate_runs_and_artifacts(self) -> None:
        with self.assertRaises(ValueError):
            self._load([row(1, RUN_A), row(2, RUN_A)])
        with self.assertRaises(ValueError):
            self._load([row(1, RUN_A), row(1, RUN_B)])

    def test_rejects_invalid_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "approved.json"
            path.write_text("{not json", encoding="utf-8")
            with self.assertRaises(ValueError):
                public_history.approved_rows(path)


class IdentityTests(unittest.TestCase):
    def test_returns_the_run_id_and_exact_byte_digest(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "run.json"
            data = json.dumps({"id": RUN_A, "verdict": "PASS"}, indent=2).encode()
            path.write_bytes(data)
            self.assertEqual(public_history.identity(path), (RUN_A, sha256(data).hexdigest()))
            path.write_bytes(data + b"\n")  # one byte more is a different revision
            self.assertNotEqual(public_history.identity(path)[1], sha256(data).hexdigest())


class AssembleTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.output = self.tmp / "public-history"
        self.manifests: dict[int, bytes] = {}
        self.calls: list[tuple[str, ...]] = []
        self.entries_per_artifact = 1
        self.saved: list[tuple[Path, Path]] = []
        for patcher in (
            mock.patch.object(public_history, "call", side_effect=self._call),
            mock.patch.object(public_history, "save_run", side_effect=self._save_run),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def _manifest(self, artifact: int, run: str) -> bytes:
        data = json.dumps({"id": run, "artifact": artifact}).encode()
        self.manifests[artifact] = data
        return data

    def _call(self, *args: str) -> None:
        self.calls.append(args)
        if args[0] == "livingproof-results-github-actions":
            self.assertEqual(args[1], "load")
            repo, artifact = args[2].split("#")
            self.assertEqual(repo, REPO)
            store = Path(args[args.index("--output") + 1])
            run = {1: RUN_A, 2: RUN_B}[int(artifact)]
            for n in range(self.entries_per_artifact):
                snapshot = store / "runs" / (run if n == 0 else f"extra-{n}")
                snapshot.mkdir(parents=True)
                (snapshot / "run.json").write_bytes(self.manifests[int(artifact)])
        elif args[0] == "livingproof-reporter":
            Path(args[args.index("--output") + 1]).mkdir(parents=True)

    def _save_run(self, staged: Path, snapshot: Path) -> None:
        self.saved.append((staged, snapshot))

    def _write(self, rows: list[dict]) -> Path:
        path = self.tmp / "approved.json"
        path.write_text(json.dumps(rows), encoding="utf-8")
        return path

    def test_loads_only_the_approved_artifact_ids_then_verifies_and_assembles(self) -> None:
        digest_a = sha256(self._manifest(1, RUN_A)).hexdigest()
        digest_b = sha256(self._manifest(2, RUN_B)).hexdigest()
        selection = self._write([row(1, RUN_A, digest_a), row(2, RUN_B, digest_b)])
        public_history.assemble(REPO, selection, self.output)
        loads = [c for c in self.calls if c[0] == "livingproof-results-github-actions"]
        self.assertEqual([c[2] for c in loads], [f"{REPO}#1", f"{REPO}#2"])
        for c in self.calls:
            for forbidden in ("list", "--workflow", "--prefix", "--include-pull-requests"):
                self.assertNotIn(forbidden, c)
        self.assertEqual([c[0] for c in self.calls[-2:]], ["livingproof-results", "livingproof-reporter"])
        verify, assemble = self.calls[-2:]
        self.assertEqual(verify[1], "verify")
        self.assertEqual(assemble[1], "assemble")
        staged = Path(verify[2])
        self.assertEqual(assemble[assemble.index("--results-dir") + 1], str(staged))
        self.assertEqual(assemble[assemble.index("--output") + 1], str(self.output))
        self.assertEqual([s[0] for s in self.saved], [staged, staged])
        self.assertEqual(len(self.saved), 2)
        self.assertTrue(self.output.is_dir())

    def test_a_mismatched_manifest_hash_fails_before_verify_or_assemble(self) -> None:
        self._manifest(1, RUN_A)
        selection = self._write([row(1, RUN_A, "0" * 64)])
        with self.assertRaisesRegex(ValueError, "does not match the approved run or revision"):
            public_history.assemble(REPO, selection, self.output)
        self.assertEqual(self.saved, [])
        self.assertFalse(any(c[0] in ("livingproof-results", "livingproof-reporter") for c in self.calls))
        self.assertFalse(self.output.exists())

    def test_a_mismatched_run_id_fails(self) -> None:
        digest = sha256(self._manifest(1, RUN_A)).hexdigest()
        selection = self._write([row(1, RUN_B, digest)])
        with self.assertRaises(ValueError):
            public_history.assemble(REPO, selection, self.output)
        self.assertFalse(self.output.exists())

    def test_an_artifact_holding_more_than_one_run_fails(self) -> None:
        digest = sha256(self._manifest(1, RUN_A)).hexdigest()
        self.entries_per_artifact = 2
        selection = self._write([row(1, RUN_A, digest)])
        with self.assertRaisesRegex(ValueError, "one run in the selected artifact"):
            public_history.assemble(REPO, selection, self.output)
        self.assertEqual(self.saved, [])

    def test_rejects_a_bad_repository_without_calling_anything(self) -> None:
        selection = self._write([row()])
        for repo in ("", "owner", "a/b/c", "owner/na me", "owner/name;x", "https://x/y"):
            with self.subTest(repo=repo), self.assertRaises(ValueError):
                public_history.assemble(repo, selection, self.output)
        self.assertEqual(self.calls, [])

    def test_rejects_an_existing_or_symlinked_output(self) -> None:
        selection = self._write([row()])
        self.output.mkdir()
        with self.assertRaisesRegex(ValueError, "fresh output path"):
            public_history.assemble(REPO, selection, self.output)
        link = self.tmp / "link"
        link.symlink_to(self.tmp / "nowhere")
        with self.assertRaisesRegex(ValueError, "fresh output path"):
            public_history.assemble(REPO, selection, link)
        self.assertEqual(self.calls, [])

    def test_rejects_an_invalid_selection_without_calling_anything(self) -> None:
        selection = self._write([row(digest="nope")])
        with self.assertRaises(ValueError):
            public_history.assemble(REPO, selection, self.output)
        self.assertEqual(self.calls, [])


class QualifyExactTests(unittest.TestCase):
    """qualify-exact with the Results CLIs mocked by fakes that write real files."""

    NAMES = ("published-a", "pr-only", "main-no-publish", "published-d")
    ARTIFACTS = {"published-a": 11, "published-d": 14}
    RUNS = {
        "published-a": "01a28307-d921-7318-907d-1b117b2ceed0",
        "pr-only": "01a28307-d921-7318-907d-1b117b2ceed1",
        "main-no-publish": "01a28307-d921-7318-907d-1b117b2ceed2",
        "published-d": "01a28307-d921-7318-907d-1b117b2ceed3",
    }

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.fixtures = self.tmp / "publication-fixtures"
        self.work = self.tmp / "work"
        self.work.mkdir()
        for name in self.NAMES:
            snapshot = self.fixtures / name / "runs" / self.RUNS[name]
            (snapshot / "evidence").mkdir(parents=True)
            (snapshot / "run.json").write_text(json.dumps({"id": self.RUNS[name]}), encoding="utf-8")
            (snapshot / "evidence" / f"{name}.txt").write_text(f"evidence {name}\n", encoding="utf-8")
        self.by_artifact = {self.ARTIFACTS["published-a"]: "published-a",
                            self.ARTIFACTS["published-d"]: "published-d"}
        self.leak: str | None = None
        self.drop_evidence = False
        self.calls: list[tuple[str, ...]] = []
        self.saved: list[Path] = []
        for patcher in (
            mock.patch.object(public_history, "call", side_effect=self._call),
            mock.patch.object(public_history, "save_run", side_effect=lambda staged, snapshot: self.saved.append(snapshot)),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def _call(self, *args: str) -> None:
        self.calls.append(args)
        if args[0] == "livingproof-results-github-actions":
            name = self.by_artifact[int(args[2].split("#")[1])]
            store = Path(args[args.index("--output") + 1])
            shutil.copytree(self.fixtures / name / "runs", store / "runs")
        elif args[0] == "livingproof-reporter":
            self._assemble_site(Path(args[args.index("--output") + 1]))

    def _assemble_site(self, site: Path) -> None:
        by_run = {run: name for name, run in self.RUNS.items()}
        names = [by_run[snapshot.name] for snapshot in self.saved]
        if self.leak:
            names.append(self.leak)
        runs = []
        for name in names:
            (snapshot,) = (self.fixtures / name / "runs").iterdir()
            target = site / "runs" / snapshot.name
            shutil.copytree(snapshot, target)
            if self.drop_evidence:
                shutil.rmtree(target / "evidence")
            runs.append({"id": snapshot.name})
        (site / "index.html").write_text("<html></html>", encoding="utf-8")
        (site / "index.json").write_text(json.dumps({"count": len(runs), "runs": runs}), encoding="utf-8")

    def _qualify(self) -> None:
        public_history.qualify_exact(REPO, self.fixtures, self.work, dict(self.ARTIFACTS))

    def test_assembles_the_approved_runs_and_writes_the_records(self) -> None:
        self._qualify()
        rows = json.loads((self.work / "approved.json").read_text(encoding="utf-8"))
        self.assertEqual(
            rows,
            [{"artifact_id": 11, "run_id": self.RUNS["published-a"],
              "manifest_sha256": sha256((self.fixtures / "published-a" / "runs" / self.RUNS["published-a"] / "run.json").read_bytes()).hexdigest()},
             {"artifact_id": 14, "run_id": self.RUNS["published-d"],
              "manifest_sha256": sha256((self.fixtures / "published-d" / "runs" / self.RUNS["published-d"] / "run.json").read_bytes()).hexdigest()}],
        )
        mismatched = json.loads((self.work / "mismatched.json").read_text(encoding="utf-8"))
        self.assertEqual(mismatched[0]["manifest_sha256"], "0" * 64)
        self.assertEqual(mismatched[1], rows[1])
        self.assertFalse((self.work / "unapproved-history").exists())
        listing = (self.work / "qualified-history-files.txt").read_text(encoding="utf-8")
        self.assertIn(f"runs/{self.RUNS['published-a']}/evidence/published-a.txt", listing)
        self.assertNotIn(self.RUNS["pr-only"], listing)
        self.assertNotIn("main-no-publish", listing)
        self.assertTrue((self.work / "qualified-history.tar").is_file())
        loads = [c[2] for c in self.calls if c[0] == "livingproof-results-github-actions"]
        # Two approved loads for the real assemble, then the first load of the negative control.
        self.assertEqual(loads, [f"{REPO}#11", f"{REPO}#14", f"{REPO}#11"])

    def test_fails_when_a_pull_request_run_reaches_the_bundle(self) -> None:
        self.leak = "pr-only"
        with self.assertRaises(AssertionError):
            self._qualify()

    def test_fails_when_a_saved_but_unpublished_run_reaches_the_bundle(self) -> None:
        self.leak = "main-no-publish"
        with self.assertRaises(AssertionError):
            self._qualify()

    def test_fails_when_approved_evidence_is_missing(self) -> None:
        self.drop_evidence = True
        with self.assertRaisesRegex(AssertionError, "Missing evidence"):
            self._qualify()

    def test_fails_when_a_mismatched_hash_is_accepted(self) -> None:
        real_assemble = public_history.assemble

        def lenient(repo, selection, output):
            rows = json.loads(Path(selection).read_text(encoding="utf-8"))
            if rows[0]["manifest_sha256"] == "0" * 64:
                output.mkdir()
                return None
            return real_assemble(repo, selection, output)

        with mock.patch.object(public_history, "assemble", side_effect=lenient):
            with self.assertRaisesRegex(AssertionError, "Mismatched manifest was accepted"):
                self._qualify()

    def test_fails_when_a_rejected_selection_still_writes_output(self) -> None:
        real_assemble = public_history.assemble

        def noisy(repo, selection, output):
            try:
                return real_assemble(repo, selection, output)
            except ValueError:
                output.mkdir()
                raise

        with mock.patch.object(public_history, "assemble", side_effect=noisy):
            with self.assertRaisesRegex(AssertionError, "wrote output"):
                self._qualify()

    def test_fails_on_an_unexpected_rejection_reason(self) -> None:
        real_assemble = public_history.assemble

        def other_error(repo, selection, output):
            rows = json.loads(Path(selection).read_text(encoding="utf-8"))
            if rows[0]["manifest_sha256"] == "0" * 64:
                raise ValueError("something else broke")
            return real_assemble(repo, selection, output)

        with mock.patch.object(public_history, "assemble", side_effect=other_error):
            with self.assertRaisesRegex(AssertionError, "Unexpected rejection"):
                self._qualify()

    def test_fails_when_the_index_lists_the_wrong_runs(self) -> None:
        site = self.work / "public-history"
        site.mkdir()
        (site / "index.html").write_text("x", encoding="utf-8")
        for index in ({"count": 1, "runs": [{"id": self.RUNS["published-a"]}]},
                      {"count": 2, "runs": [{"id": self.RUNS["published-a"]}, {"id": self.RUNS["pr-only"]}]},
                      {"count": 3, "runs": [{"id": self.RUNS["published-a"]}, {"id": self.RUNS["published-d"]}]}):
            with self.subTest(index=index):
                (site / "index.json").write_text(json.dumps(index), encoding="utf-8")
                with self.assertRaises(AssertionError):
                    public_history.require_exact_bundle(
                        site,
                        {n: self.RUNS[n] for n in public_history.APPROVED},
                        {n: self.RUNS[n] for n in public_history.UNAPPROVED},
                    )

    def test_fails_when_the_bundle_has_no_index_page(self) -> None:
        site = self.work / "public-history"
        site.mkdir()
        (site / "index.html").write_text("", encoding="utf-8")
        with self.assertRaisesRegex(AssertionError, "no index.html"):
            public_history.require_exact_bundle(site, {}, {})


class ParseArtifactsTests(unittest.TestCase):
    def test_accepts_exactly_the_approved_fixtures(self) -> None:
        self.assertEqual(
            public_history.parse_artifacts(["published-d=7", "published-a=3"]),
            {"published-d": 7, "published-a": 3},
        )

    def test_rejects_anything_else(self) -> None:
        for values in ([], ["published-a=3"], ["published-a=3", "published-d=0"],
                       ["published-a=3", "published-d=x"], ["published-a=3", "published-d"],
                       ["published-a=3", "published-a=4", "published-d=5"],
                       ["published-a=3", "published-d=5", "pr-only=6"],
                       ["published-a=3", "published-d=-5"], ["published-a=3", "published-d=5.0"]):
            with self.subTest(values=values), self.assertRaises(ValueError):
                public_history.parse_artifacts(values)


class WorkflowHistoryHelperTests(unittest.TestCase):
    def test_require_membership_demands_exactly_the_expected_runs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            results = Path(tmp)
            (results / "runs" / RUN_A).mkdir(parents=True)
            (results / "runs" / RUN_B).mkdir()
            (results / "index.json").write_text(
                json.dumps({"count": 2, "runs": [{"id": RUN_A}, {"id": RUN_B}]}), encoding="utf-8"
            )
            workflow_history.require_membership(results, {RUN_A, RUN_B})
            for wrong in ({RUN_A}, {RUN_A, "other"}, {RUN_A, RUN_B, "other"}):
                with self.subTest(wrong=wrong), self.assertRaises(AssertionError):
                    workflow_history.require_membership(results, wrong)

    def test_zip_store_round_trips_run_files_only(self) -> None:
        from io import BytesIO
        from zipfile import ZipFile

        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp)
            (store / "runs" / RUN_A / "evidence").mkdir(parents=True)
            (store / "runs" / RUN_A / "run.json").write_text("{}", encoding="utf-8")
            (store / "runs" / RUN_A / "evidence" / "a.txt").write_text("a", encoding="utf-8")
            (store / "index.json").write_text("{}", encoding="utf-8")
            with ZipFile(BytesIO(workflow_history.zip_store(store))) as archive:
                self.assertEqual(
                    sorted(archive.namelist()),
                    sorted([f"runs/{RUN_A}/run.json", f"runs/{RUN_A}/evidence/a.txt"]),
                )
            self.assertEqual(
                set(workflow_history.files_under(store / "runs" / RUN_A)),
                {Path("run.json"), Path("evidence/a.txt")},
            )


class RequireAdapterTests(unittest.TestCase):
    """The internal hook must fail loudly on version or signature drift."""

    def _fake_adapter(self, function: object) -> mock._patch:
        package = types.ModuleType("livingproof_results_github_actions")
        adapter = types.ModuleType("livingproof_results_github_actions.adapter")
        adapter.load_workflow_artifact = function  # type: ignore[attr-defined]
        package.adapter = adapter  # type: ignore[attr-defined]
        return mock.patch.dict(
            sys.modules,
            {"livingproof_results_github_actions": package,
             "livingproof_results_github_actions.adapter": adapter},
        )

    def _pinned(self, installed: str = workflow_history.ADAPTER_VERSION) -> mock._patch:
        return mock.patch.object(workflow_history, "version", return_value=installed)

    def test_accepts_the_pinned_version_and_signature(self) -> None:
        def load_workflow_artifact(owner, repo, workflow, output_dir, token, *, name_prefix=None,
                                   limit=1, include_pull_requests=False, include_workflow_dispatch=False, json_fetcher=None,
                                   zip_fetcher=None, notify_legacy=None):
            return {}

        with self._pinned(), self._fake_adapter(load_workflow_artifact):
            self.assertIs(workflow_history.require_adapter(), load_workflow_artifact)

    def test_fails_loudly_on_a_different_release(self) -> None:
        with self._pinned("4.7.0"), self.assertRaisesRegex(RuntimeError, "pinned to"):
            workflow_history.require_adapter()

    def test_fails_loudly_on_signature_drift(self) -> None:
        def drifted(owner, repo, workflow, output_dir, token, *, limit=1):
            return {}

        with self._pinned(), self._fake_adapter(drifted):
            with self.assertRaisesRegex(RuntimeError, "signature drifted"):
                workflow_history.require_adapter()

    def test_pins_match_the_manual_lock_in_every_place(self) -> None:
        lock = (ROOT / "tools/manual/requirements.lock").read_text(encoding="utf-8")

        def locked(package: str) -> str:
            match = re.search(rf"^{re.escape(package)}==(\S+)", lock, re.M)
            self.assertIsNotNone(match, package)
            assert match
            return match.group(1)

        results = locked("livingproof-results")
        adapter = locked("livingproof-results-github-actions")
        reporter = locked("livingproof-reporter")
        self.assertEqual(workflow_history.ADAPTER_VERSION, adapter)
        workflow = (ROOT / ".github/workflows/qualify-public-history.yml").read_text(encoding="utf-8")
        taskfile = (ROOT / "Taskfile.yml").read_text(encoding="utf-8")
        requirements = (ROOT / "tools/manual/requirements.in").read_text(encoding="utf-8")
        for env_name, version in (
            ("RESULTS_VERSION", results),
            ("RESULTS_GITHUB_ACTIONS_VERSION", adapter),
            ("REPORTER_VERSION", reporter),
        ):
            self.assertIn(f"{env_name}: '{version}'", workflow)
        for package, version in (
            ("livingproof-results", results),
            ("livingproof-results-github-actions", adapter),
            ("livingproof-reporter", reporter),
        ):
            self.assertIn(f"--with {package}=={version}", taskfile)
        # requirements.in names only the direct requirements; livingproof-results comes in through them.
        for package, version in (("livingproof-results-github-actions", adapter), ("livingproof-reporter", reporter)):
            self.assertIn(f"{package}=={version}", requirements)


if __name__ == "__main__":
    unittest.main()
