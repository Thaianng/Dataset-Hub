# Portal verification

- [x] Internal administrator creates a partner and a restricted partner administrator.
- [x] Partner administrator creates annotator/reviewer accounts; other partners and internal administrator privileges remain inaccessible.
- [x] A newly handed-off dataset can create queued CVAT jobs, assign members and enforce quotas without the old team setup.
- [x] Annotator submission, per-image review, correction/reassignment and final internal acceptance preserve existing audit rules.
- [x] Active provisioning prevents premature version publication; accepted engagements create exactly one version.
- [x] Shared portal routes, login and responsive navigation work on the current server; production ingress/DNS status is reported accurately.
- [x] Runtime images include every migration and browser/type/lint/integration checks pass before publishing.

Public hostname: the cluster ingress returns HTTP 200 with the labeling Host header and TLS is ready. Cloudflare still returns HTTP 404; its origin routing is pending. Do not treat this as a completed public rollout.
