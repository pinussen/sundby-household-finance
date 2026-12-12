# Privacy-safe Git history remediation plan (staged; execution not authorized)

**Status:** planning only. Do not rewrite or force-push shared history, delete refs, contact GitHub Support, change repository visibility, or create a replacement repository under this plan. Obtain a separate explicit execution decision after review.

## Inventory to capture before any rewrite

1. Record the canonical repository URL and default branch; enumerate every remote branch, tag, GitHub pull-request head/base/merge ref, release/tag, fork, and any deployment mirror. Capture immutable object IDs and a dated inventory in private operator notes, not a public issue.
2. Enumerate local clones/worktrees and agents that have fetched affected objects. Include CI caches/artifacts, release assets, package artifacts, Actions caches/logs where applicable, mirrors and backups. Never copy or publish actual financial data during inventory.
3. Identify suspect commits/objects by metadata/content classification without reproducing sensitive values. Have the repository owner review the exact affected object set and the replacement commits.
4. Check whether any affected content was released or copied outside GitHub. Git ref cleanup cannot revoke external copies.

## Identity controls before new work

- Configure a reviewed public author name and GitHub `noreply` email locally for this repository or individual operation only. Do not change global Git identity.
- Obtain the correct GitHub `noreply` address for every human/agent that may author or commit. Verify both author and committer fields for all proposed commits before publishing.
- Do not use credentials or unreviewed private email addresses as Git identity. Do not rewrite an agent's global configuration.

## Coordinated rewrite (requires separate approval)

1. Freeze merges and ask every contributor/operator to stop pushes and record their local uncommitted changes separately. Do not overwrite or discard those changes.
2. Make an independently verified fresh clone of the current canonical history. Create a private, access-controlled backup snapshot of the pre-rewrite repository and its refs; do not put it in this source checkout or a public artifact.
3. Rewrite only the owner-approved affected history, preserving unrelated reviewed changes. Audit all reachable commits, trees, blobs, tags, signatures, author/committer metadata and release artifacts. Run the synthetic test suite and public-metadata/privacy checks on the rewritten candidate.
4. Obtain owner review of the exact old/new ref map, commit metadata, tree diff and test evidence. Check again for newly moved refs immediately before execution.
5. With an explicit execution authorization, update the approved branch/tag/PR refs using the agreed GitHub-supported procedure. This plan itself does not authorize force-push or ref deletion. Coordinate PR closure/recreation or base/head changes with reviewers; never silently drop review context.
6. Instruct every collaborator to archive needed uncommitted work, discard old clones only after confirming that work is preserved, and freshly clone the rewritten canonical repository. Do not merge old branches or push old commits back. Verify clone refs and commit IDs with each contributor.

## GitHub-hosted and external objects

After approved ref updates, inspect whether GitHub still exposes old commit/blob URLs, PR refs, cached diffs, Actions artifacts/logs, releases, package versions, forks or mirrors. Public-GitHub object retention may outlive ref deletion. Prepare a support request with only object IDs and the minimum necessary context; the repository owner must approve and submit it. Support cleanup is not guaranteed. Rotate any credentials disclosed in reachable artifacts using the appropriate owner/provider process, outside this job. Update mirrors and private backups under their operators' procedures.

## Completion criteria for a separately authorized execution

- The owner-approved inventory has an explicit disposition for every branch, tag, PR ref, fork/mirror and known artifact location.
- Every retained reachable commit has reviewed author and committer identities; no old affected refs are reintroduced by clones, automation or merges.
- CI, metadata checks, test suite and a fresh-clone verification pass on the replacement history.
- Collaborator clone coordination and any GitHub-support request are tracked privately with owner decisions and outcomes.
- Repository visibility remains unchanged unless separately decided by the owner.
