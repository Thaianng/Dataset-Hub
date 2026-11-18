# Instrumentation for diagnosis

How to use and extend logs, metrics and traces to find a bug in a running system. Designing permanent observability for a launch belongs to `ship-safely`; this file covers the part a debugger needs.

## Which signal answers which question

| Signal | Answers | Use it to |
|---|---|---|
| Metric | That something is wrong, how often, how slow in aggregate | Find when it started and how widespread it is |
| Trace | Where the time or the failure sits across hops | Pick the service or call to look into |
| Log | Why, for one specific case | Read the actual values at the point of failure |

Go in that order: metric to bound the time window, trace to pick the component, logs for the reason. Jumping straight to grepping logs across the whole system is the slow path.

When reading latency, use percentiles (p50, p95, p99). An average hides the one request in a hundred that takes ten seconds, and that request is usually the bug report.

## Start from the question

Before adding a single line, write the two or three questions the new output must answer, for example:

```
1. Does the retry fire, and how many times, for the failing order?
2. What does the provider return on the attempt that fails: timeout, 4xx or 5xx?
3. Is the payload the same on each attempt?
```

Every line you add should map to one of them. If you cannot write the questions, you are not ready to instrument; you will log everything and learn nothing.

## Temporary debug logging

```ts
const DBG = '[DBG-4471]';
console.error(DBG, 'charge:attempt', { orderId, attempt, amount, t: Date.now() });
// ... the call ...
console.error(DBG, 'charge:result', { orderId, attempt, status: res.status, ms: Date.now() - t0 });
```

- One tag per investigation, so `grep -rn "DBG-4471"` finds every line to delete afterwards.
- Log before and after the suspect operation, not only after; a missing "result" line is itself evidence of a hang or a throw.
- Print values as an object, never interpolated into a sentence. `"[object Object]"` in a log is a sign the value was stringified by accident.
- Write to stderr in CLI tools and test runs so output is not swallowed or reordered with stdout.
- Remove it when the regression test exists.

## Making existing logs usable

Three properties decide whether a log can answer a question at all.

**A stable event name and structured fields.** Prose built by string interpolation cannot be filtered or counted.

```ts
// hard to query
logger.info(`Payment ${id} failed for user ${userId} after ${n} retries`);

// queryable: filter on event, group by errorCode
logger.warn({ event: 'payment_failed', paymentId: id, provider, errorCode: err.code, attempt: n });
```

**A correlation ID on every line.** Generate one at the system boundary, or accept the one the caller sent, and attach it to every log line and outbound call. Without it, lines from concurrent requests interleave and one request cannot be reconstructed.

```ts
app.use((req, res, next) => {
  req.id = req.headers['x-request-id'] ?? crypto.randomUUID();
  req.log = logger.child({ requestId: req.id });
  res.setHeader('x-request-id', req.id);
  next();
});
```

**The entry point, when several paths write to one log.** A correlation ID identifies a run; it does not say whether the scheduler, a replay endpoint or a manual CLI invocation started it. If that is not stamped where the run starts and carried across the same boundaries as the ID (queue metadata, headers), attribution falls back to elimination against records that may no longer exist. A field that merely tends to correlate with one entry point is a hint, not proof.

```ts
export const runLog = (entryPoint: 'scheduler' | 'replay_endpoint' | 'cli', runId: string) =>
  logger.child({ entryPoint, requestId: runId });
```

If the logs you need to read lack one of these, adding it is a legitimate part of the fix, and worth keeping.

## Levels

| Level | Meaning | While debugging |
|---|---|---|
| error | An invariant broke; someone may need to act | Start here; find the first one in time, not the loudest |
| warn | Degraded but handled: a retry succeeded, a fallback was used | Often the real story; a burst of warnings before the first error is the lead-up |
| info | A significant business event | Use to place the failure in the sequence of events |
| debug | Diagnostic detail, off in production by default | Turn on for the narrowest scope and shortest time that answers the question |

## What must not be logged

Secrets, tokens, passwords, session identifiers, full card numbers, and personal data beyond what the question needs. Log pipelines are a common leak path, and debug lines are the usual culprit. Choose the fields to log explicitly instead of dumping a whole request body or object. If a debug line had to include something sensitive to answer the question, it is on the list of lines that must be deleted, and the report should say that it was.

## Metrics during a hunt

- Do not add a metric labelled with user IDs, raw URLs, request IDs or error message text. Each distinct label value is a separate time series, and unbounded labels overload the metrics backend. Per-case detail belongs in logs and traces.
- For a request-driven service, the three numbers that locate most problems are rate, error rate and duration, per endpoint and per external dependency. For a resource such as a queue or a pool: utilization, saturation (how much is waiting) and errors.
- If every endpoint slowed at the same moment, look at shared resources (connection pool, memory, a common dependency) before any single handler.

## Traces during a hunt

- A trace that stops at a queue or an async boundary means context was not propagated across it; the missing half is still running, just not linked. Look for it by time and correlation ID.
- Compare one slow trace against one normal trace of the same route and diff the spans, rather than studying the slow one alone.

## Check that the instrumentation itself works

Instrumentation is code and can be wrong. After adding it, trigger the path on purpose and look at the real output: the line appears, the fields hold values rather than `undefined` or `[object Object]`, the correlation ID matches across lines, and nothing sensitive is in it. A debugging session built on a logging statement that never ran is a common way to lose an hour.
