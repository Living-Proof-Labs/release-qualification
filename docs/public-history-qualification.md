<!-- SPDX-License-Identifier: Apache-2.0 -->

# Qualify public report History

Report History loads recent saved Results from the default branch of the
verification workflow. A push or dispatch that saves Results is eligible
whether or not it publishes Pages. The publish input controls deployment,
not membership. Pull-request runs stay out by default.

The workflow-history fixture exercises the released Results GitHub Actions
4.4.0 loader with the same workflow filename and Results prefix that Report
Action infers for the template, `verify-and-report.yml` and
`livingproof-results-`. All fixtures use the standard artifact names.
Two main mock runs (A and D) model publish opt-in, C models a main save
without publication, and B models a pull request targeting main. History
contains exactly A, C and D, and their original evidence and manifests
match byte for byte. An explicit limit of 20 demonstrates multiple history
entries; a control using the default limit of one shows only one. A separate
control shows the pull request becomes eligible only with PR opt-in.

The other fixture checks a separate Results primitive: when a caller loads
an explicit list of artifact IDs, it receives only the selected snapshots
and rejects a mismatched manifest hash. That proof does not define History
membership or require a publication-only artifact prefix.

This workflow models the events with synthetic fixtures. It does not run or
deploy the real customer workflow, change the template, or add any store.
