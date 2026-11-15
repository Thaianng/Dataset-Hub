# Partner annotation workflow

One partner owns each dataset engagement. Reviewers may annotate before submission and approve their own edits with audit history. Each image requires a review decision. Only Hub administrators accept complete jobs or approve in bulk. A rejection round counts once per job; at the limit, reviewers explicitly select a replacement. Existing annotations and assignments are preserved.

- [x] Persist frame review decisions and append-only audit history; invalidate decisions after annotation changes. Verify revision conflicts and submission/acceptance gates through live integration tests.
- [x] Scope partner engagements, membership and quotas; expose reviewer queue and controlled reassignment. Verify cross-team access and rejection-round accounting.
- [x] Add frame review actions and compact responsive CVAT toolbar. Verify button authorization, review transitions and toolbar overflow in browser.
- [x] Add engagement management and reviewer workforce UI; make admin annotator statistics read-only. Verify dataset ownership and member filtering.
- [x] Test migrations, workforce planning and native CVAT transitions; run TypeScript, scoped ESLint, component builds and browser checks. Gitea main remains user-managed.

Implementation extends existing Job stage/state transitions rather than adding a second review pipeline. Submitted labels are locked; reviews refer to current label content and assignment. Document-level labels require invalidation across affected pages. API permissions are authoritative, including native CVAT endpoints. Existing job-level approvals never become fabricated per-image decisions.

Accepted partner engagements publish one immutable dataset version after every job passes admin acceptance. Live data keeps saved drafts for editing and history; version selection only takes accepted CVAT content. Manual freezing cannot bypass an active engagement. Publication retries use a deterministic name and verified checkpoint provenance to recover cross-database commits without duplicate versions.
