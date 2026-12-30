<!-- SPDX-License-Identifier: Apache-2.0 -->

# Draft 1 qualification lane (template MCP review offer and submit-review)

This page describes the lane that qualifies the Draft 1 configuration
verification-report-template will ship for MCP human review
([release-qualification#42](https://github.com/Living-Proof-Labs/release-qualification/issues/42)):
relative report paths, with no hardcoded public report root. It matches
[verification-report-template#51](https://github.com/Living-Proof-Labs/verification-report-template/pull/51)
and runs on the released `livingproof` 17.9.29 image
(`ghcr.io/living-proof-labs/livingproof:17.9.29@sha256:14d3dbb6f8fa74069354673b5346602298253c6a7e95e1958f07da16e2f83626`),
which ships `livingproof-reporter` 5.16.11, `livingproof-evaluator-mcp` 2.14.21, `livingproof-verifier` 20.19.10, and
`livingproof-results-github-actions` 4.8.16, with no package overrides.
`qualify.yml` qualifies the same 17.9.29 image.

## Files

- [`.github/workflows/verify-and-report.yml`](../.github/workflows/verify-and-report.yml):
  a copy of the template's `verify-and-report.yml` plus the review offer.
  Verify, Save results (`livingproof-results-github-actions` `v4.8.5`), and
  Report (history, `limit: 20`) are the template steps. Then the released
  `prepare-review-history` Action
  (`Living-Proof-Labs/livingproof-evaluator-mcp/.github/actions/prepare-review-history@dcc2f085fa3f53f7b3915231057f5f63e2960fc0`,
  v2.14.9), run inside the released image (delegating generic history
  preparation to `livingproof-results-github-actions`), loads the default-branch
  history, merges this run's just-saved Results passed as `current-results`
  (`${{ runner.temp }}/livingproof-results`, where Verify saves them),
  overlays accepted review revisions and attaches the AI Agent
  offer to every run in the history with relative `run/<run id>/` links,
  with `submission-workflow` derived from the repository and no
  `public-report-root`. As in verification-report-template#51, there is no
  second Report. A final step fails the run if any offer is not a relative
  link or names a hardcoded report root.
- [`.github/livingproof/verify.json`](../.github/livingproof/verify.json): the
  template's G1 MuJoCo walk-hallway config, with the package versions that
  `livingproof` 17.9.29 ships (`unitree-g1` 5.6.13, `mujoco` 9.5.11,
  `livingproof-evaluator-run` 3.2.7, `livingproof-evaluator-scenario` 2.7.16, `livingproof-evaluator-health` 2.3.28).
- [\`.github/workflows/submit-review.yml\`](../.github/workflows/submit-review.yml):
  the shared receiver. It looks up which workflow saved the reviewed run's
  revision-1 Results. Runs saved by \`verify-and-report.yml\` go to the released
  v2.14.9 intake with no \`public-report-root\`,
  \`original-workflow: .github/workflows/verify-and-report.yml\`,
  \`site-prefix: livingproof-report-site-\` and \`report-layout: shared\`. Every
  other run keeps the existing Qualify intake inputs unchanged.
- [\`qualification/draft-1/submit-review.yml\`](../qualification/draft-1/submit-review.yml):
  the thin wrapper proposed for the template, identical to the Draft 1 branch
  of the live receiver.

## Why prepare-review-history builds the history

\`attach-review-offer\` accepts only a single-run report:
\`review_report.build\` in \`livingproof-evaluator-mcp\` 2.12.0 unpacks exactly
one run id. The template's Report step renders up to 20 runs of history, so
attaching the offer to that output fails as soon as the lane has saved a second
run. \`prepare-review-history\` handles multi-run history, attaches offers, and overlays
\`r2+\` revisions, and it writes relative links when no public root is given.

## Publication

This repository deploys only its released manual through \`pages.yml\`, and
\`tools/check.py\` forbids Pages deployment outside it. The lane therefore keeps
the review-ready history as a workflow artifact instead of deploying it:
\`draft-1-review-history-<run>-<attempt>\`. Download and serve it locally to
inspect the AI Agent offer and the resolved run URL.

After a successful \`submit-review\` dispatch on the default branch,
\`verify-and-report.yml\` runs again on \`workflow_run\` and rebuilds the
review-ready history with the same \`prepare-review-history\` Action (with no
fallback, so a missing default-branch history fails), which now overlays the accepted revision. The rebuilt
history is kept as \`draft-1-review-history-republished-<run>-<attempt>\`, and
its job summary lists each run's revision and verdict.

## Running it

- Pull request that changes the lane: runs Verify and report on the pull
  request head. Pull request saves stay out of the default-branch history, so
  on the lane's own pull request the history is assembled from that run's
  Results.
- Push to \`main\` that changes the lane: saves a revision-1 run by \`push\`.
- Actions, then **Verify and report**, then **Run workflow**.
- Reviews: dispatch **Receive a human evaluation** on \`main\` from a human
  account.
