# SPDX-License-Identifier: Apache-2.0
"""Tests for the Draft 1 template qualification lane (release-qualification#42)."""

from __future__ import annotations

import json
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LANE = ROOT / ".github/workflows/verify-and-report.yml"
RECEIVER = ROOT / ".github/workflows/submit-review.yml"
TEMPLATE_WRAPPER = ROOT / "qualification/draft-1/submit-review.yml"
CONFIG = ROOT / ".github/livingproof/verify.json"
QUALIFY = ROOT / ".github/workflows/qualify.yml"

RUNTIME_17_8_8 = (
    "ghcr.io/living-proof-labs/livingproof:17.8.8"
    "@sha256:d53cc7b91731d8066f58d62e176a068573e92c372499384597552fab3eb59da0"
)
MCP_2_12_0 = "e06a4ae8da7690c84d19a524cb3d49e51f7b0916"
PREPARE_REVIEW_HISTORY_2_13_2 = (
    "Living-Proof-Labs/livingproof-evaluator-mcp/.github/actions/prepare-review-history"
    "@1726cc769a6440f9251cfd7bbae76678b4fb6894 # v2.13.2"
)


class DraftOneLaneTests(unittest.TestCase):
    def test_lane_uses_released_17_8_8_without_package_overrides(self) -> None:
        text = LANE.read_text(encoding="utf-8")
        self.assertIn(f"RUNTIME: {RUNTIME_17_8_8}", text)
        self.assertNotIn("livingproof:17.8.6", text)
        for override in ("packages:", "verifier-version:", "reporter-version:", "results-version:"):
            self.assertNotIn(override, text)
        self.assertNotIn("livingproof install", text)

    def test_lane_pins_released_mcp_2_12_0_and_has_no_public_report_root(self) -> None:
        text = LANE.read_text(encoding="utf-8")
        self.assertNotIn("attach-review-offer@", text)
        self.assertNotIn("public-report-root", text)
        self.assertNotIn("docs.livingprooflabs.com/release-qualification/docs/reports", text)

    def test_both_jobs_prepare_history_with_released_prepare_review_history(self) -> None:
        # verification-report-template#51 prepares the review-ready history with
        # prepare-review-history@v2.13.2 in both jobs instead of inline scripts.
        text = LANE.read_text(encoding="utf-8")
        verify = text.split("  verify-and-report:\n", 1)[1].split("  republish-reviewed-history:\n", 1)[0]
        republish = text.split("  republish-reviewed-history:\n", 1)[1]
        for job in (verify, republish):
            self.assertEqual(job.count(f"uses: {PREPARE_REVIEW_HISTORY_2_13_2}"), 1)
            self.assertIn("output: ${{ runner.temp }}/draft-1-review-history", job)
            self.assertIn("image: ${{ env.RUNTIME }}", job)
            self.assertIn(
                "submission-workflow: https://github.com/${{ github.repository }}/actions/workflows/submit-review.yml",
                job,
            )
            self.assertIn("original-workflow: .github/workflows/verify-and-report.yml", job)
            self.assertIn("site-prefix: livingproof-report-site-", job)
            self.assertNotIn("python -m livingproof_evaluator_mcp.review_history", job)
            self.assertNotIn("draft_1_history.sh", job)
            self.assertNotIn("docker run", job)
        # Only the pull request may fall back to this run's Results.
        self.assertIn(
            "fallback-results: ${{ github.event_name == 'pull_request' && "
            "format('{0}/livingproof-results', runner.temp) || '' }}",
            verify,
        )
        self.assertNotIn("fallback-results", republish)

    def test_lane_jobs_time_out_after_10_minutes(self) -> None:
        text = LANE.read_text(encoding="utf-8")
        self.assertEqual(text.count("timeout-minutes: 10"), 2)
        self.assertNotIn("timeout-minutes: 20", text)

    def test_lane_renders_no_second_report(self) -> None:
        # As in verification-report-template#51, only the history Report runs.
        text = LANE.read_text(encoding="utf-8")
        self.assertEqual(text.count("uses: Living-Proof-Labs/report-action@"), 1)
        self.assertNotIn("- name: Report this run", text)
        self.assertNotIn("draft-1-run-report-", text)

    def test_lane_keeps_template_report_step_and_does_not_deploy_pages(self) -> None:
        text = LANE.read_text(encoding="utf-8")
        self.assertIn("target: ${{ github.repository }}\n          limit: '20'", text)
        for token in ("pages: write", "id-token: write", "deploy-pages", "upload-pages-artifact"):
            self.assertNotIn(token, text)

    def test_lane_republishes_history_after_a_successful_review(self) -> None:
        text = LANE.read_text(encoding="utf-8")
        self.assertIn("workflow_run:", text)
        self.assertIn("workflows: [Receive a human evaluation]", text)
        self.assertIn("republish-reviewed-history:", text)

    def test_lane_config_matches_template_shape_with_shipped_versions(self) -> None:
        config = json.loads(CONFIG.read_text(encoding="utf-8"))
        self.assertNotIn("name", config["trial"])
        self.assertEqual(config["trial"]["robot"], "unitree-g1@5.2.1")
        self.assertEqual(config["trial"]["sim"], "mujoco@9.3.14")
        self.assertEqual(config["trial"]["scenario"], "walk-hallway@0.2.0")
        self.assertEqual(config["trial"]["world"], {"id": "hallway-open", "version": "0.2.0"})
        self.assertEqual(
            [(e["package"], e["version"]) for e in config["evaluators"]],
            [("livingproof-evaluator-run", "3.1.29"), ("livingproof-evaluator-scenario", "2.5.4")],
        )

    def test_receiver_routes_draft_1_runs_to_relative_intake_and_keeps_qualify_inputs(self) -> None:
        text = RECEIVER.read_text(encoding="utf-8")
        self.assertIn("if: steps.route.outputs.producer == 'draft-1'", text)
        self.assertIn(f"human-evaluation-intake@{MCP_2_12_0} # v2.12.0", text)
        draft = text.split("Receive a review of a Draft 1 template-lane run", 1)[1]
        self.assertNotIn("public-report-root", draft)
        for line in (
            "original-workflow: .github/workflows/verify-and-report.yml",
            "site-prefix: livingproof-report-site-",
            "report-layout: shared",
        ):
            self.assertIn(line, draft)
        qualify = text.split("Receive a review of a Qualify run", 1)[1].split("Receive a review of a Draft 1", 1)[0]
        for line in (
            "human-evaluation-intake@94e0e0bcf404b7fe78ba9f5599c235c91d7c8007 # v2.11.0",
            "public-report-root: https://docs.livingprooflabs.com/release-qualification/docs/reports",
            "original-workflow: .github/workflows/qualify.yml",
            "site-prefix: qualification-report-site-",
        ):
            self.assertIn(line, qualify)

    def test_template_wrapper_matches_receiver_inputs_and_draft_1_intake(self) -> None:
        wrapper = TEMPLATE_WRAPPER.read_text(encoding="utf-8")
        receiver = RECEIVER.read_text(encoding="utf-8")
        inputs = lambda t: t.split("    inputs:\n", 1)[1].split("\npermissions:", 1)[0]
        self.assertEqual(inputs(wrapper), inputs(receiver))
        self.assertNotIn("public-report-root:", wrapper)
        self.assertIn(f"human-evaluation-intake@{MCP_2_12_0} # v2.12.0", wrapper)
        self.assertIn("original-workflow: .github/workflows/verify-and-report.yml", wrapper)

    def test_qualify_workflow_is_unchanged(self) -> None:
        # The Draft 1 lane must stay out of qualify.yml. qualify.yml itself may
        # move to a newer released RUNTIME (here livingproof 17.8.8).
        qualify_text = QUALIFY.read_text(encoding="utf-8")
        self.assertIn(
            "RUNTIME: ghcr.io/living-proof-labs/livingproof:17.8.8"
            "@sha256:d53cc7b91731d8066f58d62e176a068573e92c372499384597552fab3eb59da0",
            qualify_text,
        )
        self.assertNotIn("verify-and-report.yml", qualify_text)
        self.assertNotIn("draft-1-review-history", qualify_text)


if __name__ == "__main__":
    unittest.main()
