<!-- SPDX-License-Identifier: Apache-2.0 -->

# Draft 1 qualification lane (template MCP review offer and submit-review)

This page describes the lane that qualifies the Draft 1 configuration
verification-report-template will ship for MCP human review
([release-qualification#42](https://github.com/Living-Proof-Labs/release-qualification/issues/42)):
relative report paths, with no hardcoded public report root. It matches
[verification-report-template#51](https://github.com/Living-Proof-Labs/verification-report-template/pull/51)
and runs on the released \`livingproof\` 17.8.8 image
(\`ghcr.io/living-proof-labs/livingproof:17.8.8@sha256:d53cc7b91731d8066f58d62e176a068573e92c372499384597552fab3eb59da0\`),
which ships \`livingproof-evaluator-mcp\` 2.13.2, with no package overrides.
\`qualify.yml\` qualifies the same 17.8.8 image.

## Files

- [\`.github/workflows/verify-and-report.yml\`](../.github/workflows/verify-and-report.yml):
  a copy of the template's \`verify-and-report.yml\` plus the review offer.
  Verify, Save results and Report (history, \`limit: 20\`) are the template
  steps. Then the released \`prepare-review-history\` Action
  (\`Living-Proof-Labs/livingproof-evaluator-mcp/.github/actions/prepare-review-history@1726cc769a6440f9251cfd7bbae76678b4fb6894\`,
  v2.13.2), run inside the released image, loads the default-branch history,
  overlays accepted review revisions and attaches the AI Agent
  offer to every run in the history with relative \`run/<run id>/\` links. A
  second Report renders this run alone, and \`attach-review-offer\` v2.12.0
  (\`e06a4ae8da7690c84d19a524cb3d49e51f7b0916\`) attaches the relative offer to
  it with \`image: ${{ env.RUNTIME }}\`, no \`public-report-root\`, and
  \`submission-workflow\` derived from the repository. A final step fails the
  run if any offer is not a relative link or names a hardcoded report root.
- [\`.github/livingproof/verify.json\`](../.github/livingproof/verify.json): the
  template's G1 MuJoCo walk-hallway config, with the package versions that
  \`livingproof\` 17.8.8 ships (\`unitree-g1\` 5.2.1, \`mujoco\` 9.3.14,
  \`livingproof-evaluator-run\` 3.1.29, \`livingproof-evaluator-scenario\` 2.5.4).
- [\`.github/workflows/submit-review.yml\`](../.github/workflows/submit-review.yml):
  the shared receiver. It looks up which workflow saved the reviewed run's
  revision-1 Results. Runs saved by \`verify-and-report.yml\` go to the released
  v2.12.0 intake with no \`public-report-root\`,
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
the review-ready history and single-run review report as workflow artifacts
instead of deploying them:
\`draft-1-review-history-<run>-<attempt>\` and
\`draft-1-run-review-report-<run>-<attempt>\`. Download and serve one locally to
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
