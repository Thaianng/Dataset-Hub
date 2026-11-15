# Partner labeling portal

The internal Hub owns partners, their initial administrator accounts, dataset engagements and final acceptance. The shared `labeling.vts-ai.space` portal owns partner member creation, job provisioning, assignment, quotas and frame review. Partners share storage and CVAT services, with server-side membership and active-engagement boundaries; no datasets are copied. Existing job IDs and annotations are preserved.

Reviewer approval remains per image. Only internal administrators accept completed jobs; one version is published after all jobs and provisioning in an engagement finish. Partner administrators are restricted annotator accounts, never CVAT staff or Hub administrators. New accounts belong to one partner. Legacy internal administrators retain internal privileges.

- [x] Add partner administrator membership and bounded account/provisioning APIs. Verify role escalation, cross-partner access, closed engagements and failed requests.
- [x] Scope native CVAT resources to active partner engagements, preserving normal internal use and prior reviewer gates. Verify forged IDs and direct API requests.
- [x] Separate internal partner management from the partner work queue and team page; remove embedded management panels from CVAT Jobs. Verify task creation with zero existing jobs and accessible responsive layouts.
- [x] Configure the shared portal hostname, local preview and host-scoped cookies. Preserve existing login and annotation links.
- [x] Test real database/CVAT workflows, migrations, packaged images, TypeScript, lint and browser journeys on the current server. Publish the verified branch to GitHub and push the Gitea feature branch for the user to merge, as required by AGENTS.md.

The portal uses the existing red/cream theme, compact tables, one primary action per view and a dedicated work/team navigation. No nested full-page scroll panel or unrelated CVAT management navigation is shown to partner accounts. DNS/TLS must cover the shared portal hostname.

Local Docker deployment includes migrations through engine.0122. Real PostgreSQL/S3/Iceberg and native CVAT import-worker checks pass, including cross-partner denials and accepted-version gates. The Kubernetes ingress and TLS certificate are ready; public Cloudflare routing must point the labeling hostname to the same origin as datahub. Kubernetes application rollout follows the user’s Gitea main merge.
