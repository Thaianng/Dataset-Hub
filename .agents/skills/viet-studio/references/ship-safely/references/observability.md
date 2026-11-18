# Observability: logs, metrics, traces, alerts

Code you cannot observe is code you cannot operate. If a feature ships without telemetry, the first reported bug is archaeology instead of a query. Instrument as you build; "after it works" becomes "after the first incident", which is the most expensive time to learn you are blind.

## 1. Start from on-call questions

Write two to four questions an on-call engineer will ask about this feature. Every signal must answer one. If you cannot name the questions, you will log everything and learn nothing.

| Signal | Answers | Cost | Example |
|---|---|---|---|
| Structured log | What happened in this specific case? | Per event; grows with traffic | `payment_failed` with the provider's error code |
| Metric | How often and how fast, in aggregate? | Fixed per series; cheap to query | p99 latency of provider calls |
| Trace | Where did the time go across services? | Per request; usually sampled | One slow checkout broken down by hop |

Metrics tell you that something is wrong, traces where, logs why.

## 2. Structured logging

Each line is an object with a stable event name and machine-readable fields.

```typescript
logger.warn({
  event: 'payment_failed',
  paymentId: id,
  provider: 'stripe',
  errorCode: err.code,
  attempt: n,
}, 'payment failed');
```

### Levels

| Level | Meaning | On-call action |
|---|---|---|
| `error` | An invariant broke; someone may need to act | Investigate |
| `warn` | Degraded but handled: a retry worked, a fallback was used | Watch the trend |
| `info` | A significant business event: order placed, job finished | None |
| `debug` | Diagnostic detail | Off in production |

An `error` that nobody needs to act on is a `warn`. Mislabeled levels are how real errors get ignored.

### Correlation

Generate or accept a request ID at the edge and attach it to every log line, span and outbound call. Without it, one request cannot be rebuilt from interleaved logs.

```typescript
app.use((req, res, next) => {
  req.id = req.headers['x-request-id'] ?? crypto.randomUUID();
  req.log = logger.child({ requestId: req.id });
  res.setHeader('x-request-id', req.id);
  next();
});
```

### Name the entry point

A correlation ID identifies a run. It does not say which code path started it. When a scheduler, a replay endpoint and a manual command all run the same job and write to one log, their lines are interchangeable, and attribution falls back to cross-reading other systems' records for as long as those happen to exist. Stamp the entry point where the run starts and carry it with the correlation ID.

```typescript
export const runLog = (entryPoint: 'scheduler' | 'replay_endpoint' | 'cli', runId: string) =>
  logger.child({ entryPoint, requestId: runId });
```

Both fields must cross the same boundaries: HTTP headers, queue message metadata. A worker that re-derives the entry point is guessing. Avoid naming the field `source`; common log schemas reserve that for network fields.

### What never goes in a log

- Passwords, tokens, API keys, session identifiers, full card numbers
- Raw personal data; log an internal ID instead
- Whole request or response bodies, or auth headers

Allowlist the fields you log. For calls to external services, log metadata only: endpoint, status, latency, attempt number, sanitized identifiers. Telemetry pipelines are a classic route for data leaks because many people and vendors can read them.

## 3. Metrics

- **Request-driven code: rate, errors, duration** for every endpoint and for every external dependency.
- **Resources (queues, pools, hosts): utilization, saturation, errors.** For queues and workers, track depth, age of the oldest item and processing duration.

```typescript
const httpDuration = new Histogram({
  name: 'http_request_duration_seconds',
  help: 'HTTP request duration',
  labelNames: ['method', 'route', 'status_class'],
  buckets: [0.05, 0.1, 0.25, 0.5, 1, 2.5, 5],
});
```

### Cardinality

Each unique combination of label values is a separate time series. Labels must come from small fixed sets.

| Fine as a label | Never a label |
|---|---|
| `route="/api/tasks/:id"` | the raw URL |
| `status_class="5xx"` | the error message text |
| `provider="stripe"` | user ID, tenant ID, email, request ID |

High-cardinality detail belongs in logs and traces, where it is indexed per event instead of per series.

### Percentiles, not averages

An average hides the one percent of users having a terrible time. Record latency as a histogram and read p50, p95 and p99. Choose buckets around the latency you promise, so the percentile you alert on is not interpolated across a wide bucket.

## 4. Tracing

Use the vendor-neutral standard (OpenTelemetry). Initialize it at process start, before other imports, so auto-instrumentation can patch HTTP, RPC and database clients.

```typescript
// tracing.ts: import before anything else
import { NodeSDK } from '@opentelemetry/sdk-node';
import { getNodeAutoInstrumentations } from '@opentelemetry/auto-instrumentations-node';

new NodeSDK({
  serviceName: 'checkout-service',
  instrumentations: [getNodeAutoInstrumentations()],
}).start();
```

- Add manual spans only around meaningful internal units of work (`applyDiscounts`, `chargeProvider`), with the attributes on-call will filter by.
- Propagate context across every boundary: W3C `traceparent` on outbound HTTP, trace metadata on queue messages. A trace dies at the first gap.
- No secrets or personal data in span attributes.
- Sample at a low rate at the head by default. If the backend supports tail sampling, keep all errors.

Two services is already enough to have cross-service latency questions that logs cannot answer.

## 5. Alerting

Alert on symptoms users feel, not on causes.

| Symptom: page | Cause: dashboard only |
|---|---|
| Error rate over 1 percent for 5 minutes | CPU at 85 percent |
| p99 latency over 2 seconds | One instance restarted |
| Oldest queue item over 10 minutes | Disk at 70 percent |

Cause alerts fire when nothing is wrong and miss the failures nobody predicted. Symptom alerts fire exactly when users are hurt, whatever the cause.

Rules for every alert:

1. **Actionable.** If the response is "ignore it, it heals itself", delete the alert.
2. **Linked to a runbook.**
3. **Threshold and duration justified** by the service objective or by history, not a guess. The numbers in the table are placeholders to replace with your own.
4. **One of two severities:** page (user-facing, act now) or ticket (degradation, act this week). A third tier becomes noise that teaches people to ignore all of them.
5. **Test-fired once** by lowering the threshold, to confirm it reaches the right channel and the runbook link works.

An alert that fires daily and is acknowledged without action must be fixed or deleted. Tuning "later" does not happen; the missed real page does.

### Runbooks

A runbook answers three things without making the reader think. Store it next to the code, named after the alert.

```markdown
# Runbook: high error rate on /api/tasks
**Means:** database connection pool likely exhausted, or a bad deploy.
**First check:** active client connections against the pool limit:
  `SELECT count(*) FROM pg_stat_activity WHERE backend_type = 'client backend';`
  If over the limit, restart the worker pool and check for a leaked transaction.
**Escalate to:** database on-call.
```

Add steps only when the first check is not enough to decide. Five steps covering the three common causes beat twenty that get skimmed. Update the runbook as part of closing each incident that used it; a stale runbook gives false confidence.

## 6. Dashboards

- One service-health view: error rate, p99 latency, traffic, saturation.
- One dependency view: error rate and latency per downstream service.
- Each panel answers one of the on-call questions. A dashboard built without questions shows everything except the answer.
- Default time range of one to six hours, not thirty days.

## 7. Verify the telemetry

Instrumentation is code and can be wrong. Before calling it done:

- Force an error in staging, then find it in the logs by request ID. Confirm the fields are structured and not `[object Object]`.
- Send test traffic and confirm the metric series appear with the expected labels and sane values.
- Follow one request across services in the trace view with no broken spans.
- Fire each new alert once.
- Have someone diagnose an induced failure from telemetry alone, without reading the source.

## Pre-launch gate

- [ ] Structured logs reach the aggregator
- [ ] Rate, errors and duration visible for every new endpoint and dependency
- [ ] At least one symptom-based alert, with a runbook, test-fired
- [ ] A request can be traced across every service it touches
- [ ] On-call knows where the runbooks are

## Full checklist

Logging:

- [ ] Structured, with stable event names
- [ ] Correlation ID on every line, propagated on every outbound call and queue message
- [ ] Entry-point field on any stream written by more than one entry point
- [ ] Levels used consistently
- [ ] No secrets, tokens or raw personal data; fields allowlisted
- [ ] Real output spot-checked

Metrics:

- [ ] Rate, errors, duration per endpoint and per dependency
- [ ] Utilization, saturation, errors per resource; depth and age per queue
- [ ] Latency as a histogram with p50, p95, p99 queryable
- [ ] All labels bounded; status grouped by class

Tracing:

- [ ] Initialized before other imports; auto-instrumentation on
- [ ] Context propagated in and out, including through queues
- [ ] Manual spans only where they add meaning
- [ ] Sampling configured; errors kept where possible

Alerting:

- [ ] Symptom-based, actionable, with runbook
- [ ] Two severities only
- [ ] Thresholds justified
- [ ] Each test-fired
- [ ] Nothing that fires daily without action

## Red flags

- A change adding retries, queues or external calls with no new telemetry
- Log lines built by string interpolation
- No request ID, so each line is an orphan
- User IDs, URLs or error text as metric labels
- Latency reported as an average
- Humans paged for CPU while the user-facing error rate goes unwatched
- "Works on my machine" as the only evidence that a production feature is healthy
