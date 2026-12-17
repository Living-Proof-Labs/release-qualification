<!-- SPDX-License-Identifier: Apache-2.0 -->

# Release qualification

Cross-repository release qualification for Living Proof Labs across supported
robot, simulator, and scenario combinations.

Start with the [repository overview](../README.md) for the short local and
continuous integration paths, or read the [contribution guide](contribute.md).
While this repository remains private, the manual and trial reports are retained
as GitHub Actions workflow artifacts rather than published on GitHub Pages.

## Verification pipeline

1. **Deterministic repository checks (`task verify`):** Validates SPDX headers,
   guideline pins, action SHA pins, container digest pins, mock fixture schema,
   private artifact-only guardrails, and verification-gate completeness.
2. **Mock `Verify → Results → Report` smoke (`smoke`):** Runs
   `Living-Proof-Labs/verify-action`,
   `Living-Proof-Labs/livingproof-results-github-actions`, and
   `Living-Proof-Labs/report-action` on one inexpensive mock run inside the
   pinned `livingproof` runtime container.
3. **Qualification matrix (`Qualify` workflow):** Runs the checked-in
   [qualification matrix](qualification-matrix.md) on demand and on
   batch-update pull requests. Informational, outside the required gate.
4. **Repository manual (`task manual:verify`):** Builds and validates this
   manual from checked-in Markdown and `Taskfile.yml`, keeping the output as a
   14-day workflow artifact.

## Related manuals

- [Documentation home](https://docs.livingprooflabs.com/)
- [Verify Action](https://docs.livingprooflabs.com/verify-action/)
- [GitHub Actions results storage](https://docs.livingprooflabs.com/livingproof-results-github-actions/)
- [Report Action](https://docs.livingprooflabs.com/report-action/)
