# SPDX-License-Identifier: Apache-2.0
"""Offline unit tests for the separate GitLab qualification path."""

from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import check as repo_check  # noqa: E402
import qualify_gitlab  # noqa: E402

SAMPLE_COMMIT = "48e51380b5815a0f2e0d71c33577978b029aeccb"
SAMPLE_DIGEST = "sha256:6f8e5233f216990624d968a7d3d80f4775d78e0646a07e9a245fd9bb6d3be81c"
SAMPLE_IMAGE_REF = f"ghcr.io/living-proof-labs/livingproof:17.9.33@{SAMPLE_DIGEST}"
SAMPLE_RUN_ID = "01a2cad2-2c83-7dc2-abac-580c5fdf9b7d"
SAMPLE_OLDER_ID = "01a2cac5-7765-7fce-8455-9669b3aed02c"
SAMPLE_PAGES = "https://verification-report-template-6e3429.gitlab.io"
SAMPLE_PROJECT = "living-proof-labs/templates/verification-report-template"
SAMPLE_PIPELINE_URL = f"https://gitlab.com/{SAMPLE_PROJECT}/-/pipelines/3267303597"
SAMPLE_JOB_URL = f"https://gitlab.com/{SAMPLE_PROJECT}/-/jobs/19434118846"
SAMPLE_ARTIFACT_BYTES = b'{"ok":true}\n'
SAMPLE_ARTIFACT_SHA = hashlib.sha256(SAMPLE_ARTIFACT_BYTES).hexdigest()
TARGET_FILE = ROOT / "gitlab/template.json"


def _target() -> dict[str, str]:
    return {
        "format": qualify_gitlab.TARGET_FORMAT,
        "id": "gitlab-template-g1-mujoco-walk-hallway",
        "gitlab_host": "gitlab.com",
        "project": SAMPLE_PROJECT,
        "ref": "main",
        "pages_url": SAMPLE_PAGES,
        "expected_source_kind": "gitlab-ci-artifacts",
        "purpose": "Test target",
    }


def _index(
    *,
    runs: list[dict] | None = None,
    count: int | None = None,
    source: dict | None = None,
    more_available: object = False,
    limit: object = 20,
    include_limit: bool = True,
) -> dict:
    run_rows = runs if runs is not None else [
        {
            "id": SAMPLE_OLDER_ID,
            "verdict": "PASS",
            "started_at": "2026-12-31T06:24:28Z",
            "manifest": f"runs/{SAMPLE_OLDER_ID}/run.json",
        },
        {
            "id": SAMPLE_RUN_ID,
            "verdict": "PASS",
            "started_at": "2026-12-31T06:38:21Z",
            "manifest": f"runs/{SAMPLE_RUN_ID}/run.json",
        },
    ]
    doc = {
        "producer": {"name": "livingproof-results", "version": "4.10.16"},
        "source": source if source is not None else {
            "kind": "gitlab-ci-artifacts",
            "location": SAMPLE_PROJECT,
            "ref": "main",
        },
        "generated_at": "2026-12-31T06:43:49Z",
        "count": len(run_rows) if count is None else count,
        "more_available": more_available,
        "runs": run_rows,
    }
    if include_limit:
        doc["limit"] = limit
    return doc


def _run(
    *,
    ci_run_url: str = SAMPLE_PIPELINE_URL,
    image: dict | None = None,
    verdict: str = "PASS",
    evaluators: list[dict] | None = None,
) -> dict:
    return {
        "format": "livingproof-run-result/2.0.0",
        "id": SAMPLE_RUN_ID,
        "verdict": verdict,
        "started_at": "2026-12-31T06:38:21Z",
        "provenance": {
            "verifier_version": "20.22.2",
            "commit": SAMPLE_COMMIT,
            "completed_at": "2026-12-31T06:41:37Z",
            "ci_run_url": ci_run_url,
            "image": image if image is not None else {
                "version": "17.9.33",
                "ref": SAMPLE_IMAGE_REF,
                "digest": SAMPLE_DIGEST,
            },
            "packages": [
                {"distribution": "livingproof-verifier", "version": "20.22.2", "source": "image"},
                {"distribution": "livingproof-unitree-g1", "version": "5.6.13", "source": "image"},
            ],
        },
        "evaluators": evaluators if evaluators is not None else [
            {"id": "livingproof-run-integrity", "version": "3.2.7", "verdict": "PASS"},
            {"id": "livingproof-scenario", "version": "2.8.4", "verdict": "PASS"},
            {"id": "advisory-check", "version": "1.0.0", "participation": "advisory", "verdict": None},
            {"id": "guide-check", "version": "1.0.0", "participation": "instructional", "verdict": None},
        ],
        "artifacts": [
            {
                "path": "evaluators/livingproof-run-integrity/result.json",
                "sha256": SAMPLE_ARTIFACT_SHA,
                "size_bytes": len(SAMPLE_ARTIFACT_BYTES),
            }
        ],
    }


def _make_fetcher(responses: dict[str, bytes]):
    def _fetch(url: str, *, max_bytes: int = 0, allowed_origin: str | None = None) -> bytes:
        if allowed_origin is not None and not url.startswith(allowed_origin + "/"):
            raise qualify_gitlab.GitLabQualifyError(f"origin mismatch: {url}")
        if url not in responses:
            raise qualify_gitlab.GitLabQualifyError(f"HTTP 404: {url}")
        data = responses[url]
        if max_bytes and len(data) > max_bytes:
            raise qualify_gitlab.GitLabQualifyError(f"Response exceeded {max_bytes} bytes")
        return data

    return _fetch


class TargetValidationTests(unittest.TestCase):
    def test_checked_in_target_is_valid(self) -> None:
        target = qualify_gitlab.load_target(TARGET_FILE)
        self.assertEqual(target["project"], SAMPLE_PROJECT)
        self.assertEqual(target["pages_url"], SAMPLE_PAGES)

    def test_rejects_github_host_http_url_and_trailing_newline(self) -> None:
        bad = _target()
        bad["gitlab_host"] = "github.com"
        bad["pages_url"] = "http://example.gitlab.io"
        bad["id"] = "valid-id\n"
        errors = qualify_gitlab.validate_target(bad)
        self.assertTrue(any("gitlab_host" in e for e in errors), errors)
        self.assertTrue(any("pages_url" in e for e in errors), errors)
        self.assertTrue(any("whitespace" in e for e in errors), errors)

    def test_rejects_unknown_field_and_bad_project(self) -> None:
        bad = _target()
        bad["extra"] = "no"
        bad["project"] = "group/-/bad"
        errors = qualify_gitlab.validate_target(bad)
        self.assertTrue(any("unknown field" in e for e in errors), errors)
        self.assertTrue(any("project" in e for e in errors), errors)


class QualifyGitLabTests(unittest.TestCase):
    def _responses(
        self,
        *,
        index_doc: dict | None = None,
        run_doc: dict | None = None,
        artifact: bytes = SAMPLE_ARTIFACT_BYTES,
    ) -> dict[str, bytes]:
        return {
            f"{SAMPLE_PAGES}/index.json": json.dumps(index_doc if index_doc is not None else _index()).encode("utf-8"),
            f"{SAMPLE_PAGES}/runs/{SAMPLE_RUN_ID}/run.json": json.dumps(run_doc if run_doc is not None else _run()).encode("utf-8"),
            f"{SAMPLE_PAGES}/runs/{SAMPLE_RUN_ID}/evaluators/livingproof-run-integrity/result.json": artifact,
        }

    def test_qualifies_latest_pipeline_run_and_verifies_artifacts(self) -> None:
        record = qualify_gitlab.qualify_gitlab(
            _target(),
            verify_artifacts=True,
            fetcher=_make_fetcher(self._responses()),
        )
        self.assertEqual(record["format"], qualify_gitlab.RECORD_FORMAT)
        self.assertEqual(record["run"]["id"], SAMPLE_RUN_ID)
        self.assertEqual(record["run"]["ci_provider"], "gitlab")
        self.assertEqual(record["run"]["ci_run_kind"], "pipelines")
        self.assertEqual(record["run"]["ci_run_id"], "3267303597")
        self.assertEqual(record["report_url"], f"{SAMPLE_PAGES}/#run={SAMPLE_RUN_ID}")
        self.assertEqual(record["image"]["version"], "17.9.33")
        self.assertEqual(record["image"]["ref"], SAMPLE_IMAGE_REF)
        self.assertEqual(record["image"]["digest"], SAMPLE_DIGEST)
        self.assertEqual(record["history"]["count"], 2)
        self.assertEqual(record["artifacts_verified"], {"count": 1, "total_bytes": len(SAMPLE_ARTIFACT_BYTES)})
        self.assertEqual(qualify_gitlab.validate_record(record), [])

    def test_accepts_gitlab_job_url_and_handles_offset_ordering(self) -> None:
        runs = [
            {
                "id": SAMPLE_OLDER_ID,
                "verdict": "PASS",
                "started_at": "2026-12-31T08:00:00+02:00",  # 06:00Z
                "manifest": f"runs/{SAMPLE_OLDER_ID}/run.json",
            },
            {
                "id": SAMPLE_RUN_ID,
                "verdict": "PASS",
                "started_at": "2026-12-31T06:38:21Z",
                "manifest": f"runs/{SAMPLE_RUN_ID}/run.json",
            },
        ]
        record = qualify_gitlab.qualify_gitlab(
            _target(),
            fetcher=_make_fetcher(
                self._responses(index_doc=_index(runs=runs), run_doc=_run(ci_run_url=SAMPLE_JOB_URL))
            ),
        )
        self.assertEqual(record["run"]["id"], SAMPLE_RUN_ID)
        self.assertEqual(record["run"]["ci_run_kind"], "jobs")
        self.assertEqual(record["run"]["ci_run_id"], "19434118846")

    def test_rejects_missing_image_ref_digest_or_version(self) -> None:
        # Matches the real gap found on 2026-12-31 before verify-component exported LIVINGPROOF_IMAGE_REF.
        with self.assertRaisesRegex(qualify_gitlab.GitLabQualifyError, "LIVINGPROOF_IMAGE_REF"):
            qualify_gitlab.qualify_gitlab(
                _target(),
                fetcher=_make_fetcher(self._responses(run_doc=_run(image={"version": "17.9.33"}))),
            )
        with self.assertRaisesRegex(qualify_gitlab.GitLabQualifyError, "version"):
            qualify_gitlab.qualify_gitlab(
                _target(),
                fetcher=_make_fetcher(
                    self._responses(run_doc=_run(image={"ref": SAMPLE_IMAGE_REF, "digest": SAMPLE_DIGEST}))
                ),
            )

    def test_rejects_mismatched_image_digest(self) -> None:
        bad_image = {"version": "17.9.33", "ref": SAMPLE_IMAGE_REF, "digest": "sha256:" + "0" * 64}
        with self.assertRaisesRegex(qualify_gitlab.GitLabQualifyError, "does not match ref digest"):
            qualify_gitlab.qualify_gitlab(
                _target(),
                fetcher=_make_fetcher(self._responses(run_doc=_run(image=bad_image))),
            )

    def test_rejects_github_actions_url_and_wrong_gitlab_project(self) -> None:
        gh_url = "https://github.com/Living-Proof-Labs/release-qualification/actions/runs/123"
        with self.assertRaisesRegex(qualify_gitlab.GitLabQualifyError, "GitLab CI pipeline or job URL"):
            qualify_gitlab.qualify_gitlab(
                _target(),
                fetcher=_make_fetcher(self._responses(run_doc=_run(ci_run_url=gh_url))),
            )
        wrong_proj = "https://gitlab.com/living-proof-labs/other-project/-/pipelines/123"
        with self.assertRaisesRegex(qualify_gitlab.GitLabQualifyError, "project is"):
            qualify_gitlab.qualify_gitlab(
                _target(),
                fetcher=_make_fetcher(self._responses(run_doc=_run(ci_run_url=wrong_proj))),
            )

    def test_rejects_non_pass_verdict_and_index_disagreement(self) -> None:
        for verdict in ("FAIL", "INCONCLUSIVE", "UNSUPPORTED"):
            with self.subTest(verdict=verdict):
                with self.assertRaisesRegex(qualify_gitlab.GitLabQualifyError, "only a PASS run"):
                    qualify_gitlab.qualify_gitlab(
                        _target(),
                        fetcher=_make_fetcher(self._responses(run_doc=_run(verdict=verdict))),
                    )
        mismatch_idx = _index()
        mismatch_idx["runs"][1]["verdict"] = "FAIL"
        with self.assertRaisesRegex(qualify_gitlab.GitLabQualifyError, "index.json verdict"):
            qualify_gitlab.qualify_gitlab(_target(), fetcher=_make_fetcher(self._responses(index_doc=mismatch_idx)))
        ts_idx = _index()
        ts_idx["runs"][1]["started_at"] = "2026-12-31T06:39:00Z"
        with self.assertRaisesRegex(qualify_gitlab.GitLabQualifyError, "started_at"):
            qualify_gitlab.qualify_gitlab(_target(), fetcher=_make_fetcher(self._responses(index_doc=ts_idx)))

    def test_rejects_invalid_index_metadata(self) -> None:
        bad_source = _index(source={"kind": "github-actions", "location": SAMPLE_PROJECT, "ref": "main"})
        with self.assertRaisesRegex(qualify_gitlab.GitLabQualifyError, "source.kind"):
            qualify_gitlab.qualify_gitlab(_target(), fetcher=_make_fetcher(self._responses(index_doc=bad_source)))
        with self.assertRaisesRegex(qualify_gitlab.GitLabQualifyError, "count"):
            qualify_gitlab.qualify_gitlab(_target(), fetcher=_make_fetcher(self._responses(index_doc=_index(count=True))))
        with self.assertRaisesRegex(qualify_gitlab.GitLabQualifyError, "more_available"):
            qualify_gitlab.qualify_gitlab(
                _target(),
                fetcher=_make_fetcher(self._responses(index_doc=_index(more_available="false"))),
            )
        with self.assertRaisesRegex(qualify_gitlab.GitLabQualifyError, "limit"):
            qualify_gitlab.qualify_gitlab(
                _target(),
                fetcher=_make_fetcher(self._responses(index_doc=_index(more_available=True, include_limit=False))),
            )
        with self.assertRaisesRegex(qualify_gitlab.GitLabQualifyError, "count \\(2\\) < limit"):
            qualify_gitlab.qualify_gitlab(
                _target(),
                fetcher=_make_fetcher(self._responses(index_doc=_index(more_available=True, limit=20))),
            )
        dotdot_idx = _index(
            runs=[{"id": "a..b", "verdict": "PASS", "started_at": "2026-12-31T06:38:21Z", "manifest": "runs/a..b/run.json"}]
        )
        with self.assertRaisesRegex(qualify_gitlab.GitLabQualifyError, "safe run ID"):
            qualify_gitlab.qualify_gitlab(_target(), fetcher=_make_fetcher(self._responses(index_doc=dotdot_idx)))

    def test_rejects_corrupted_reserved_oversized_or_traversal_artifact(self) -> None:
        with self.assertRaisesRegex(qualify_gitlab.GitLabQualifyError, "exceeded|size mismatch"):
            qualify_gitlab.qualify_gitlab(
                _target(),
                verify_artifacts=True,
                fetcher=_make_fetcher(self._responses(artifact=b"short")),
            )
        with self.assertRaisesRegex(qualify_gitlab.GitLabQualifyError, "exceeded|size mismatch"):
            qualify_gitlab.qualify_gitlab(
                _target(),
                verify_artifacts=True,
                fetcher=_make_fetcher(self._responses(artifact=b'{"ok":true}\nextra')),
            )
        with self.assertRaisesRegex(qualify_gitlab.GitLabQualifyError, "SHA-256 mismatch"):
            qualify_gitlab.qualify_gitlab(
                _target(),
                verify_artifacts=True,
                fetcher=_make_fetcher(self._responses(artifact=b'{"ok":false}')),
            )
        traversal = _run()
        traversal["artifacts"][0]["path"] = "../other/secret.json"
        with self.assertRaisesRegex(qualify_gitlab.GitLabQualifyError, "safe relative|path segments"):
            qualify_gitlab.qualify_gitlab(
                _target(),
                verify_artifacts=True,
                fetcher=_make_fetcher(self._responses(run_doc=traversal)),
            )
        reserved = _run()
        reserved["artifacts"][0]["path"] = "run.json"
        with self.assertRaisesRegex(qualify_gitlab.GitLabQualifyError, "must not be 'run.json'"):
            qualify_gitlab.qualify_gitlab(
                _target(),
                verify_artifacts=True,
                fetcher=_make_fetcher(self._responses(run_doc=reserved)),
            )
        oversized = _run()
        oversized["artifacts"][0]["size_bytes"] = qualify_gitlab.MAX_ARTIFACT_BYTES + 1
        with self.assertRaisesRegex(qualify_gitlab.GitLabQualifyError, "per-artifact cap"):
            qualify_gitlab.qualify_gitlab(
                _target(),
                verify_artifacts=True,
                fetcher=_make_fetcher(self._responses(run_doc=oversized)),
            )

    def test_rejects_bad_commit_packages_and_evaluators(self) -> None:
        bad_commit = _run()
        bad_commit["provenance"]["commit"] = "not-a-sha"
        with self.assertRaisesRegex(qualify_gitlab.GitLabQualifyError, "40-character lowercase hex"):
            qualify_gitlab.qualify_gitlab(_target(), fetcher=_make_fetcher(self._responses(run_doc=bad_commit)))
        dup_pkg = _run()
        dup_pkg["provenance"]["packages"].append(
            {"distribution": "livingproof_verifier", "version": "20.22.2", "source": "image"}
        )
        with self.assertRaisesRegex(qualify_gitlab.GitLabQualifyError, "repeats distribution"):
            qualify_gitlab.qualify_gitlab(_target(), fetcher=_make_fetcher(self._responses(run_doc=dup_pkg)))
        mismatch_pkg = _run()
        mismatch_pkg["provenance"]["packages"][0]["version"] = "20.0.0"
        with self.assertRaisesRegex(qualify_gitlab.GitLabQualifyError, "conflicts with provenance.verifier_version"):
            qualify_gitlab.qualify_gitlab(_target(), fetcher=_make_fetcher(self._responses(run_doc=mismatch_pkg)))
        only_adv = _run(
            evaluators=[{"id": "advisory-only", "version": "1.0.0", "participation": "advisory", "verdict": None}]
        )
        with self.assertRaisesRegex(qualify_gitlab.GitLabQualifyError, "at least one non-advisory"):
            qualify_gitlab.qualify_gitlab(_target(), fetcher=_make_fetcher(self._responses(run_doc=only_adv)))

    def test_rejects_cross_origin_redirect_non_https_and_credentials(self) -> None:
        handler = qualify_gitlab._SameOriginRedirectHandler("https", "example.gitlab.io")

        class _Req:
            full_url = "https://example.gitlab.io/index.json"

        with self.assertRaisesRegex(qualify_gitlab.GitLabQualifyError, "cross-origin redirect"):
            handler.redirect_request(_Req(), None, 302, "Found", {}, "https://evil.example/index.json")
        with self.assertRaisesRegex(qualify_gitlab.GitLabQualifyError, "non-HTTPS"):
            qualify_gitlab.fetch_bytes("http://example.gitlab.io/index.json")
        with self.assertRaisesRegex(qualify_gitlab.GitLabQualifyError, "credentialed"):
            qualify_gitlab.fetch_bytes("https://user:pass@example.gitlab.io/index.json")
        with self.assertRaisesRegex(qualify_gitlab.GitLabQualifyError, "expected origin"):
            qualify_gitlab.fetch_bytes("https://other.gitlab.io/index.json", allowed_origin="https://example.gitlab.io")

    def test_validate_record_rejects_tampered_fields(self) -> None:
        record = qualify_gitlab.qualify_gitlab(_target(), fetcher=_make_fetcher(self._responses()))
        bad = json.loads(json.dumps(record))
        bad["report_url"] = "https://evil.example/#run=wrong"
        bad["run"]["ci_run_id"] = 3267303597
        bad["history"]["run_ids"] = []
        errors = qualify_gitlab.validate_record(bad)
        self.assertTrue(any("report_url" in e for e in errors), errors)
        self.assertTrue(any("ci_run_url" in e for e in errors), errors)
        self.assertTrue(any("history" in e for e in errors), errors)

    def test_cli_writes_record_and_summary(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "record.json"
            summary = Path(tmp) / "summary.md"
            original = qualify_gitlab.fetch_bytes
            qualify_gitlab.fetch_bytes = _make_fetcher(self._responses())
            try:
                rc = qualify_gitlab.main(
                    [
                        "qualify",
                        "--config",
                        str(TARGET_FILE),
                        "--verify-artifacts",
                        "--out",
                        str(out),
                        "--summary-md",
                        str(summary),
                    ]
                )
            finally:
                qualify_gitlab.fetch_bytes = original
            self.assertEqual(rc, 0)
            saved = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(saved["run"]["id"], SAMPLE_RUN_ID)
            self.assertIn(SAMPLE_PIPELINE_URL, summary.read_text(encoding="utf-8"))

            qualify_gitlab.fetch_bytes = _make_fetcher(self._responses(run_doc=_run(image={"version": "17.9.33"})))
            try:
                rc_fail = qualify_gitlab.main(
                    [
                        "qualify",
                        "--config",
                        str(TARGET_FILE),
                        "--out",
                        str(Path(tmp) / "should-not-exist.json"),
                    ]
                )
            finally:
                qualify_gitlab.fetch_bytes = original
            self.assertEqual(rc_fail, 2)
            self.assertFalse((Path(tmp) / "should-not-exist.json").exists())

    def test_workflow_stays_separate_and_thin(self) -> None:
        wf = ROOT / ".github/workflows/qualify-gitlab.yml"
        text = wf.read_text(encoding="utf-8")
        code = repo_check._clean_yaml_lines(text)
        self.assertIn("tools/qualify_gitlab.py qualify", code)
        self.assertIn("--config gitlab/template.json", code)
        self.assertNotIn("qualify.yml", code)
        self.assertNotIn("pages: write", code)
        self.assertIn("RUN_ID: ${{ inputs.run-id }}", code)
        self.assertNotIn('--run-id "${{', code)
        verify_code = repo_check._clean_yaml_lines((ROOT / ".github/workflows/verify.yml").read_text(encoding="utf-8"))
        self.assertNotIn("qualify-gitlab", verify_code)
        triggers, err = repo_check.workflow_triggers(text)
        self.assertIsNone(err)
        self.assertEqual(set(triggers), {"pull_request", "workflow_dispatch"})
        self.assertIn("tools/qualify.py", triggers["pull_request"] or [])
        # Ensure GitLab target lives outside qualification/** so qualify.yml is never triggered by it.
        q_triggers, q_err = repo_check.workflow_triggers((ROOT / ".github/workflows/qualify.yml").read_text(encoding="utf-8"))
        self.assertIsNone(q_err)
        q_paths = q_triggers.get("pull_request") or []
        self.assertFalse(any(p.startswith("gitlab") for p in q_paths), q_paths)
        self.assertFalse((ROOT / "qualification/gitlab-template.json").exists())


if __name__ == "__main__":
    unittest.main()
