<!-- SPDX-License-Identifier: Apache-2.0 -->

# Release qualification

Cross-repository release qualification for Living Proof Labs across supported
robot, simulator, and scenario combinations.

Start with the [repository overview](../README.md) for the short local and
continuous integration paths, read the [contribution guide](contribute.md), or
read the [release guidelines](release-guidelines.md) for when to qualify and who
decides.

**Review the qualifying results:** the
[qualification report history](qualification-history.md) links the
[published report history](reports/index.html) and the recorded last passing set.

## Verification pipeline

1. **Deterministic repository checks (`task verify`):** Validates SPDX headers,
   guideline pins, action SHA pins, container digest pins, mock fixture schema,
   GitHub Pages deployment guardrails, and verification-gate completeness.
2. **Mock `Verify → Results → Report` smoke (`smoke`):** Runs
   `Living-Proof-Labs/verify-action`,
   `Living-Proof-Labs/livingproof-results-github-actions`, and
   `Living-Proof-Labs/report-action` on one inexpensive mock run inside the
   pinned `livingproof` runtime container.
3. **Qualification matrix (`Qualify` workflow):** Runs the checked-in
   [qualification matrix](qualification-matrix.md) on demand and on
   batch-update pull requests. Informational, outside the required gate. Its
   results on `main` feed the [report history](qualification-history.md).
4. **Repository manual (`task manual:verify`):** Builds and validates this
   manual from checked-in Markdown and `Taskfile.yml`, including the report
   history. Pull requests get a preview under
   `https://docs.livingprooflabs.com/release-qualification/pr/<number>/`,
   removed when the pull request closes.
5. **Draft 1 lane (`Verify and report` workflow):** Qualifies the customer
   template's proposed MCP review offer and `submit-review` with relative
   paths on released `livingproof` 17.9.6 with `prepare-review-history` v2.14.2; see
   [Draft 1 qualification lane](draft-1-qualification.md).
6. **GitLab path (`Qualify GitLab path` workflow):** Reads and validates the
   GitLab template project's Pages `index.json` plus the selected run and its
   artifacts without copying runs across hosts; see
   [GitLab path qualification](gitlab-qualification.md).
7. **Published manual (`Release` and `Publish manual` workflows):** Each
   release on `main` publishes its manual to
   [docs.livingprooflabs.com/release-qualification](https://docs.livingprooflabs.com/release-qualification/).
   A Qualify run on `main` republishes the same release with a refreshed report
   history. No branch or pull request ever deploys over the main site.

## Related manuals

- [Documentation home](https://docs.livingprooflabs.com/)
- [Verify Action](https://docs.livingprooflabs.com/verify-action/)
- [GitHub Actions results storage](https://docs.livingprooflabs.com/livingproof-results-github-actions/)
- [Report Action](https://docs.livingprooflabs.com/report-action/)
