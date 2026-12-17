<!-- SPDX-License-Identifier: Apache-2.0 -->

# Qualify public report History

Public assembly must read an approved list of exact Results artifact IDs, run UUIDs and manifest hashes. Saving a run (even on main) is not permission to publish it. Approve at most one snapshot per run. Keep the approval list in the trusted release process; never derive it from a branch, prefix, workflow listing or untrusted PR.

The PR-only qualification workflow saves four mock fixtures under the normal Results prefix, modeling two approved publications, a PR-only run, and a main dispatch with publishing off. It uses the released Results loader in exact-ID mode, combines only the approved snapshots with Results, and checks Reporter's index and the candidate tar. An unapproved run's evidence must not be packaged at all. The first proof models the event cases in one run; it does not run or deploy the real customer workflow.

This PR does not deploy anything or change the customer template. Before template adoption, exercise the real producer events in qualification (including a non-publishing main dispatch), verify the approved selection is supplied by the release workflow, and have the release owner review the published candidate.

The simplified workflow-history fixture exercises the released Results GitHub
Actions 4.6.0 loader with `workflow: verify-and-report.yml`,
`prefix: livingproof-results-pages-`, and `limit: 20`, keeping the default
exclusion of pull requests. Synthetic GitHub responses describe two main
publishing runs, a main save with the regular Results prefix, and a pull
request that even has the publishing prefix. The test demonstrates that the
broad prefix admits the save-only run, and PR opt-in admits the PR run. The
combined filters retain only the two opted-in runs, with exact manifests and
evidence in the assembled report. This is recent Actions History only: it
does not test retention after expiration, add a store, or publish Pages.
