# Launch checklist: [feature or release name]

**Date:** [YYYY-MM-DD]
**Owner:** [who decides go or no-go]
**Watching the first hour:** [name]
**Flag:** [flag name, owner, expiry date, or "not flagged" with the reason]
**Rollback plan:** [link or path]

Mark each item done, not applicable (with a reason), or blocked. A blank item is a no-go.

## Code

- [ ] All tests pass: unit, integration, end-to-end
- [ ] Build succeeds with no warnings
- [ ] Lint and type check pass
- [ ] Reviewed and approved
- [ ] No debug output and no unresolved TODOs in production paths
- [ ] Error handling covers the expected failure modes
- [ ] CI is green on the exact commit being shipped

## Security

- [ ] No secrets in code or history
- [ ] Dependency audit shows no unmitigated critical or high findings
- [ ] Input validated on every user-facing endpoint
- [ ] Authentication and per-resource authorization in place
- [ ] Security headers configured
- [ ] Rate limiting on authentication endpoints
- [ ] CORS limited to named origins

## Performance

- [ ] Core Web Vitals in the "good" range on key pages (LCP 2.5 s or less, INP 200 ms or less, CLS 0.1 or less)
- [ ] No N+1 queries on critical paths
- [ ] Queries have the indexes they need
- [ ] Images compressed, sized and lazy-loaded
- [ ] Bundle size within budget
- [ ] Caching configured for static assets and repeated queries

## Accessibility

- [ ] Every interactive element reachable and operable by keyboard
- [ ] Screen reader conveys content and structure
- [ ] Text contrast at least 4.5:1
- [ ] Focus managed in dialogs and dynamic content
- [ ] Form errors descriptive and tied to their fields
- [ ] Automated accessibility check clean

## Infrastructure

- [ ] Production environment variables set, from code or a managed store
- [ ] Database migrations applied or staged, each with a tested down path
- [ ] DNS and TLS configured
- [ ] Static assets served from a CDN
- [ ] Health check endpoint responds
- [ ] Previous version still deployable

## Observability

- [ ] On-call questions for this feature written down
- [ ] Structured logs with correlation IDs reaching the aggregator
- [ ] Rate, errors and duration visible for each new endpoint and dependency
- [ ] At least one symptom-based alert with a runbook, test-fired
- [ ] Error reporting configured on client and server
- [ ] Baseline metrics captured for comparison

## Documentation

- [ ] README updated for any new setup step
- [ ] API documentation current
- [ ] ADR written for each costly-to-reverse decision
- [ ] Changelog entry written
- [ ] User-facing documentation updated

## Rollout plan

| Step | Audience | Start | Advance when | Result |
|---|---|---|---|---|
| 1 | Staging | | Suite green, critical flows pass | |
| 2 | Production, flag off | | Healthy, no new errors | |
| 3 | Team | | 24 h clean | |
| 4 | 5 percent | | 24 to 48 h within thresholds | |
| 5 | 25 percent | | Within thresholds | |
| 6 | 50 percent | | Within thresholds | |
| 7 | 100 percent | | Within thresholds for one week | |

Thresholds: error rate within 10 percent of baseline, p95 latency within 20 percent, no new client error types, business metric flat or better. Roll back above 2x error rate, 50 percent latency increase, or on any data integrity or security problem.

## First hour after each production step

- [ ] Health endpoint returns 200
- [ ] No new error types in the error tracker
- [ ] Latency matches baseline
- [ ] Critical user flow walked by hand
- [ ] Logs flowing and readable
- [ ] Rollback mechanism confirmed ready

## After full rollout

- [ ] Flag and old code path removed (target date: [YYYY-MM-DD])
- [ ] Rollout-only dashboards and alerts removed
- [ ] Anything telemetry failed to show has been added
