# Partner groups and job redistribution

The partner portal will organize annotators into reviewer-managed groups and redistribute unfinished images into new jobs. Internal administrators retain final acceptance. A dataset version is published only after every job in the engagement is accepted, including replacement jobs.

## Confirmed product decisions

- Multiple reviewers may jointly manage one group; each annotator belongs to one reusable partner group.
- Groups belong to the partner; job and rejection quotas remain per engagement/person.
- Redistribute rejected images and images not yet submitted. Keep accepted images and submitted work in place.
- Create replacement jobs inside each existing native CVAT task, without copying media or combining tasks.
- Preserve labels, issues, progress attribution and audit history. Only final admin acceptance of the entire engagement publishes a version.

## Existing behavior to preserve

Multiple reviewers and individual quotas already exist; reviewer permissions and queues are currently partner-wide. Reviewer assistance, per-image decisions, issue gates, stale-decision checks and final admin acceptance remain mandatory. Account deletion must retain work, decisions and issue history.

The existing workforce transfer implementation moves untouched document units through specific-frame segments. It excludes edited/rejected/review-stage work and cannot combine native tasks. Its current callers must retain those protections. Document grouping and logical page identity must remain intact; partially accepted documents must not be silently split or duplicated.

## Implementation slices

### 1. Group management

- [x] Add the agreed group/reviewer/member relationships and migration without changing existing job assignments.
- [x] Provide validated group APIs with partner isolation and administrator/reviewer boundaries.
- [x] Add a group screen using existing portal components and reviewer/member/workload summaries.
- [x] Verify duplicate membership, inactive accounts, cross-partner IDs, account deletion and empty groups in disposable databases.

### 2. Assignment and quota scope

- [x] Bind jobs to their responsible group; roster changes must not silently transfer existing work.
- [x] Apply consistent group scope to native job access, editing assistance, decisions, issues, notifications and portal queues.
- [x] Support individual job/rejection quotas and capacity summaries for responsible reviewers; partner administrators oversee all groups.
- [x] Verify forged native API requests and tasks containing jobs from different groups, not only UI visibility.

### 3. Redistribution preview

- [x] Classify images using current fingerprints, workspace generation, progress, decisions and issues.
- [x] Protect valid accepted images and excluded workflow states; preserve document units and show skipped-unit reasons.
- [x] Preview actual target jobs, images per annotator, quota conflicts and retained approved work.
- [x] Recompute the confirmed plan under existing capacity/task locks and reject stale source revisions.

### 4. Execution and recovery

- [x] Preserve saved text/HTML, geometry, progress attribution, issues and original audit history.
- [x] Ensure one active assignment per image and retire empty source work without deleting historical evidence.
- [x] Apply redistribution atomically in native PostgreSQL, with an idempotent operation identity and no remote provisioning.
- [x] Keep source work protected until target validation and cutover complete; block premature dataset publication and expose actionable failures.
- [x] Test untouched, edited, rejected, awaiting-review, accepted, empty-label and multi-page cases, duplicate requests, concurrent saves/reviews and interrupted operations.

### 5. Verification and publication

- [x] Check migrations and real PostgreSQL/S3/CVAT flows against the built image without application source mounts.
- [x] Run TypeScript, focused lint/build checks and browser flows using stable test IDs; include narrow layouts and keyboard access.
- [x] Review the final diff and preserve unrelated workspace files.
- [x] Publish the verified implementation to GitHub main.
- [ ] Push the feature branch to Gitea when authentication is available; leave its main merge to the user.

## UI direction

Keep the existing red/cream portal theme. Use a group list with clear reviewer/member counts, with quotas and redistribution inside the selected engagement. Redistribution follows source selection, allocation preview and execution with progress/error state. Prefer counts and short statuses over long explanations; retain visible field labels, inline errors, keyboard access and cancellation before execution.

## Verification evidence

- Engine migration 0125 applied to disposable PostgreSQL databases; `makemigrations --check` reports no drift.
- Built server image exercised without application source mounts against real native CVAT HTTP, PostgreSQL, S3 and Iceberg. The existing review, issue, notification, account removal, statistics, activity and release flows passed.
- Group checks covered shared reviewers, immediate grant revocation, foreign group denial, quota conflicts, stale previews/saves, duplicate/concurrent confirmations, rollback, whole-document protection, overlapping frame rejection, HTML/geometry/issue preservation, original attribution, retired sources and exactly one approved six-image release.
- The full built-image integration rerun also covered sibling jobs from different groups inside one native task, shared-reviewer HTML Save, scoped issue/comment/quota APIs and invalid rosters. Open issues blocked individual approval, admin bulk approval and job acceptance. Intentionally disabling the image approval gate made the new test fail at the expected assertion.
- Separate conversion/allocation/version guard checks: 28 passed, one environment-gated test skipped. PostgreSQL planning persistence passed separately in a disposable database.
- Browser flow used real native media and a chunks worker, with desktop/mobile screenshots. The final browser run passed, including scoped modal styles and actual image loads after redistribution.
- TypeScript, focused ESLint and production webpack validation use the repository's installed dependencies. Artifacts are under `.state/partner-groups-*`.
- A Vietnamese/English change was merged into this working branch during implementation; its changes are preserved and the new controls use the same translation system.
