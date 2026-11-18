# Server and edge: endpoints, functions, scripts, tests and builds

Read this at steps 3 and 4 of the workflow when the slow thing has no browser in it: an endpoint, an edge function, a background job, a command-line script, a test suite or a build. Query plans, indexes and schema belong to `db-craft`; the review checklist for caches, pools and handlers is in `review-deep`. This file is about finding where the time goes and the order in which to remove it.

## Contents

1. Where request time goes
2. Timing instrumentation
3. Serial calls that could run together
4. Edge functions
5. Payload size
6. Caching layers
7. Queues for slow work
8. Load testing basics
9. Slow scripts
10. Slow test suites
11. Slow builds
12. Guards for this kind of number
13. Usual causes

## 1. Where request time goes

What the client waits for is a sum. Split it before changing anything, because each part has a different owner and a different fix.

| Part | Seen as | Typical causes |
|---|---|---|
| Network to the server | `dns`, `connect`, `tls` in the `curl -w` line below | No keep-alive, a far region, a redirect first |
| Cold start | The first request after idle or a deploy is far slower than the next ones | Large bundle, heavy work at module scope, a new database connection |
| Queueing | Latency rises with concurrency while CPU and database look idle | Pool exhausted, a single-threaded process blocked, a concurrency limit |
| Your CPU | Time not covered by any await | Serialising large objects, crypto, parsing, rendering, a loop over many rows |
| Waiting on others | Time inside awaits | Database, other services, the model or payment API, object storage |
| Transfer | `total` minus `first-byte` | Large uncompressed payload |

```bash
for i in 1 2 3 4 5; do
  curl -s -o /dev/null -H 'Accept-Encoding: br, gzip' \
    -w 'dns %{time_namelookup}  connect %{time_connect}  tls %{time_appconnect}  first-byte %{time_starttransfer}  total %{time_total}  bytes %{size_download}\n' \
    https://example.com/api/items
done
```

Times are seconds from the start of the request. Server time is roughly `first-byte` minus `tls`. The first line of five shows the cold path, the rest the warm one; report them apart.

## 2. Timing instrumentation

A profiler shows CPU. Most slow endpoints are slow in waits, which only spans show. Wrap each await that leaves the process and report the spans in a `Server-Timing` header and one structured log line per request.

```ts
export function createTimer() {
  const spans: { name: string; ms: number }[] = [], t0 = performance.now();
  return {
    async span<T>(name: string, work: () => Promise<T>): Promise<T> {
      const s = performance.now();
      try { return await work(); } finally { spans.push({ name, ms: performance.now() - s }); }
    },
    header: () => [...spans, { name: 'total', ms: performance.now() - t0 }].map((s) => `${s.name};dur=${s.ms.toFixed(1)}`).join(', '),
  };
}

// in the handler
const timer = createTimer();
const user = await timer.span('user', () => getUser(id));
const items = await timer.span('items', () => listItems(user));
return json(items, { headers: { 'Server-Timing': timer.header() } });
```

Verified output for three 30 ms calls made one after another: `user;dur=30.6, settings;dur=30.3, unread;dur=30.2, total;dur=91.3`, and for the same calls under `Promise.all`: `total;dur=30.4`.

- Read it with `curl -s -o /dev/null -D - URL | grep -i server-timing`, in the Network panel's timing tab, or from page code as `performance.getEntriesByType('resource')` entries, whose `serverTiming` array carries the names and durations (same-origin, or with `Timing-Allow-Origin`).
- `total` minus the sum of the spans is your own CPU plus anything not wrapped. A large remainder means a missing span or real compute; a CPU profile settles which.
- Span names are visible to every client. Keep them generic (`db`, `auth`, `upstream`) or send the header only outside production, and keep the log line always.
- Log the spans with a request id, the route and the status, so percentiles can be computed per route. One slow request is an anecdote; p95 per route over a day is the baseline.
- On runtimes that freeze the clock while code runs, as isolate-based edge platforms do to block timing attacks, a span around pure computation reads 0. Spans around I/O still work; take CPU time from the platform's own report.
- If the project already has tracing, add spans there and skip the header. How to set up logs, metrics and traces is in `ship-safely`.

For a Node process, two readings show whether the event loop itself is the queue:

```js
import { monitorEventLoopDelay, performance } from 'node:perf_hooks';
const loop = monitorEventLoopDelay({ resolution: 10 }); loop.enable();
setInterval(() => {
  console.log('loop delay p99 ms', (loop.percentile(99) / 1e6).toFixed(1), 'utilization', performance.eventLoopUtilization().utilization.toFixed(2));
  loop.reset();
}, 10_000);
```

A p99 delay of 130 ms was reported for a 120 ms synchronous block in testing. Delay far above the 10 ms resolution means something synchronous is holding every request; find it with `node --cpu-prof` under load.

## 3. Serial calls that could run together

The most common finding in the spans is a staircase: several awaits that do not depend on each other, made one after another. Each one costs a full round trip, and from an edge location to a regional database a round trip can be 20 to 100 ms.

```ts
// serial: four round trips, about 4 x 30 ms
const user = await getUser(id);
const settings = await getSettings(id);
const unread = await countUnread(id);
const quota = await getQuota(id);

// together: the slowest of the four, about 30 ms
const [user, settings, unread, quota] = await Promise.all([getUser(id), getSettings(id), countUnread(id), getQuota(id)]);
```

- Start together only what is independent. When B needs A's result, keep that pair in order and run the pair next to the rest.
- Several statements for one database are better sent as one round trip where the driver offers it (a batch or pipeline call, or one query with a join). That beats `Promise.all`, which still opens several round trips and takes several pool connections.
- A helper that itself awaits three things serially, called from a loop or from `Promise.all` over a list, hides a staircase one level down. Read the spans, not the top-level code.
- `Promise.all` rejects on the first failure while the other calls keep running. Use `Promise.allSettled` when partial results are acceptable.
- A query per row of a previous result is the N+1 pattern. Fetch by a list of ids. Past that, `db-craft`.
- Do after the response what the response does not need: analytics writes, cache refresh, notifications. Most platforms have a way to keep the function alive for it (`waitUntil` on the execution context on edge runtimes); in a plain server, do not await it and handle its errors.

## 4. Edge functions

An edge function runs close to the user and usually far from the data. That changes where the time is.

- Cold start is paid for bundle size and module-scope work. Check the size of the deployed script, import heavy libraries inside the handler that needs them, and move table building or config parsing out of the top level unless every request needs it. Measure cold and warm apart: first request after a deploy against the median of the next twenty.
- CPU time is limited per request and billed apart from wall time. Waiting on a fetch is cheap; parsing a 5 MB JSON or resizing an image in the function is not. Read CPU and wall time from the platform's logs or live tail for the slow route before guessing which one you have.
- Every call to a regional database or service crosses the distance again. Count subrequests per request (the platform limits them too), batch them (section 3), and cache reads at the edge (section 6). If one request needs many round trips to one region, run that route in that region or use the platform's placement setting to move the function next to the data.
- Serve static files from the asset layer without invoking the function. Check the routing rules: a function that runs first for every path adds its start-up to each image and script.
- Stream large responses. Building the whole body in memory costs CPU and memory limits and delays the first byte.
- A handler that reads an asset, rewrites it and returns it on every request (injecting config or meta tags into HTML) is CPU and a cache miss each time. Cache the rewritten result, or do the rewrite at build time.
- Long work (a model call that takes tens of seconds, a report) does not belong in a request. Section 7.

## 5. Payload size

- Return what the client uses. List endpoints take a limit and return the fields of the list view, with the detail fetched per item.
- Compress JSON responses, and check that it happens (`content-encoding` in the response headers), since some platforms compress only certain content types or sizes.
- Large numeric or binary data is better as a binary body than as JSON arrays of numbers, which are several times larger and slow to parse.
- Support conditional requests (`ETag` and `If-None-Match`) for data that changes rarely, so an unchanged response is a 304 with no body.
- Measure with `bytes` and `total` minus `first-byte` from the curl line, on the throttled network profile of step 1, since payload cost is invisible on a local connection.

## 6. Caching layers

Cache after the spans show what is expensive, and as close to the client as the data allows. The rules for keys, invalidation and stampedes are in the `review-deep` performance checklist. The layers and when each fits:

| Layer | Fits | Header or mechanism | Watch for |
|---|---|---|---|
| Browser | The same user asking again | `Cache-Control: private, max-age=60` | Stale after the user's own write; invalidate on the client |
| CDN or edge cache | Public responses identical for everyone | `Cache-Control: public, s-maxage=60, stale-while-revalidate=300` | Anything personalised or behind a cookie must be `private` or `no-store`. Add `Vary` for every request header that changes the body |
| Function-level cache | Rewritten or assembled responses at the edge | The platform's cache API or key-value store | Eviction is not under your control; treat a miss as normal |
| Application memory | Small, hot, slow-changing data (config, a lookup table) | A `Map` with a size limit and a lifetime | Each instance has its own copy, and edge isolates are short-lived |
| Shared store | Results expensive to compute, read by many instances | A key-value or in-memory store | One more network hop, so it must replace something slower than itself |

Measure the hit rate after adding one. A cache with a low hit rate is a slower miss path.

## 7. Queues for slow work

When the work takes longer than a user will wait (several seconds) or longer than the platform allows, take it out of the request:

1. The request validates, stores a job row with a status, enqueues the job id, and returns 202 with the id.
2. A consumer does the work, writes the result and the final status, and retries on failure with a limit.
3. The client polls a status endpoint with a backoff, or is pushed the result.

Performance points: set the consumer's concurrency from what the downstream service can take, measure time waiting in the queue apart from processing time (both are part of what the user waits for), and make the job idempotent, since a retry will run it twice. A status endpoint that runs several queries per poll, multiplied by every waiting client, can become the hot path; give it one query. The shape of such an interface is `api-contracts` territory.

## 8. Load testing basics

One request at a time shows latency. Only load shows queueing, pool limits and contention.

- Test a production-like build with production-like data volume, on your own machine or a staging environment. Never point a load generator at production or at a third party's service without explicit permission.
- Warm up first (a few hundred requests), then measure for at least 30 seconds per level.
- Step the concurrency (1, 4, 16, 64) and record p50, p95, p99, throughput and error rate at each level. The level where p95 bends upward while throughput stops growing is the capacity, and the resource that is saturated there (CPU, pool, a lock, the event loop) is the next thing to profile.
- Count errors. A server that fails fast looks very quick.
- Keep the generator off the machine under test when the numbers matter, since it competes for CPU.

Tools that do this from the command line: `autocannon -c 16 -d 30 URL`, `oha -c 16 -z 30s URL`, `hey -c 16 -z 30s URL`, `wrk -t4 -c16 -d30s --latency URL`, and `k6` for scripted scenarios. Check `--help`, since flags differ between versions. With nothing installed, this is enough for a baseline:

```js
// node latency.mjs URL [requests=200] [concurrency=4]
const [url, n = 200, c = 4] = process.argv.slice(2);
const times = []; let started = 0, errors = 0;
await Promise.all(Array.from({ length: +c }, async () => {
  while (started++ < +n) {
    const t = performance.now();
    try { const r = await fetch(url); await r.arrayBuffer(); if (!r.ok) errors++; } catch { errors++; }
    times.push(performance.now() - t);
  }
}));
times.sort((a, b) => a - b);
const q = (p) => times[Math.min(times.length - 1, Math.floor(p * times.length))].toFixed(1);
console.log(`n ${times.length}  errors ${errors}  p50 ${q(0.5)}  p95 ${q(0.95)}  p99 ${q(0.99)}  max ${q(1)} ms`);
```

Verified output against a test endpoint with a 20 ms delay: `n 200  errors 0  p50 21.5  p95 24.2  p99 41.1  max 83.5 ms`.

## 9. Slow scripts

1. Time it as in step 2 of the workflow, with a fixed input. Then time it with half and with double the input. Time that doubles with the input is linear; time that quadruples means a nested loop over the data, which is usually the whole finding.
2. Separate waiting from computing. Compare wall time with CPU time (`time` prints both as real and user). Mostly waiting: files, network, subprocesses, and the fix is fewer or parallel operations. Mostly CPU: profile.
3. Profile:

| Runtime | Command | Read |
|---|---|---|
| Node | `node --cpu-prof --cpu-prof-dir="$out" script.js` | The `.cpuprofile` in the browser's Performance panel, or with the self-time summary in guide.md step 3 |
| Python | `python -m cProfile -o "$out/run.prof" script.py`, then `python -m pstats "$out/run.prof"` with `sort cumtime` and `stats 20`; or `py-spy record -o "$out/profile.svg" -- python script.py` for a flame graph without code changes | Functions by cumulative and own time |
| Go | `go test -bench . -cpuprofile cpu.out`, then `go tool pprof -top cpu.out` | Flat and cumulative time per function |
| Anything | Timestamps printed around each phase | The phase that holds most of the wall time |

4. The usual causes: a lookup by `find` or `in list` inside a loop (build a map or set once); reading a whole large file to use part of it (stream it); one subprocess or one network call per item (batch, or run a bounded number at once); recomputing what did not change between runs (cache by a hash of the input); string concatenation in a long loop; synchronous file calls inside a hot loop; sorting or parsing the same data repeatedly.
5. Parallelism comes after the single-threaded cost is understood. It multiplies throughput by at most the core count and adds failure modes, while removing a quadratic loop can be a factor of a thousand.

## 10. Slow test suites

Find where the time is before touching the configuration:

- Per-test and per-file durations from the runner: `pytest --durations=20`, the verbose reporters of Jest and Vitest, `go test -v`. Sort and look at the top ten. A few tests usually hold most of the time.
- Time the suite once with a single file to see fixed start-up (transform, environment setup, global fixtures) apart from test time.

Causes by frequency:

| Cause | Sign | Fix |
|---|---|---|
| Real waits | Tests with `sleep`, fixed timeouts, retries with delays | Fake timers; wait on the condition |
| Expensive setup repeated per test | A database, a browser or a server started in `beforeEach` | Start once per file or per run; reset state between tests with a transaction or a truncate |
| Environment heavier than needed | A browser-like DOM environment for pure logic tests | The plain Node environment for those files |
| No parallelism, or too much | One worker on an eight-core machine; or more workers than cores fighting over one database | Set workers to the cores available; one database or schema per worker |
| Transform cost | Start-up dominated by compiling TypeScript or a large dependency graph | The runner's cache, a faster transformer, fewer barrel imports in test entry points |
| End-to-end tests doing unit-test work | Hundreds of browser tests for logic | Move the logic checks down a level; see `test-first` |
| Unrelated tests run on every change | The whole suite for a one-file edit | The runner's changed-files or related-tests mode locally; the full suite in CI |

Deleting or skipping tests to get the time down is not an optimisation. A test that is slow because it is flaky and retried is a `test-first` problem.

## 11. Slow builds

Split the build into its phases and time each alone (step 2's timing snippet, once per phase). A typical script is several commands chained with `&&`: a data or code generation step, a type check, the bundler, then asset copying or compression.

- Generation steps that rebuild everything on every run. Skip when inputs are unchanged, keyed by a hash or by modification times, and keep them out of the dev-server start path when the output is committed or cached.
- Type checking. `tsc --extendedDiagnostics` prints time per phase and the file and type counts; `tsc --generateTrace "$out/trace"` writes a trace that shows which files and types are slow. Usual fixes: `--incremental`, project references for a large repository, `skipLibCheck`, and running the type check next to the bundler in CI as a separate job, since bundlers strip types without checking them.
- Bundling. Look for the bundler's profile or debug timing option in its `--help`. Usual costs: source maps of the most detailed kind in production builds, a transform (Babel, a PostCSS chain) applied to `node_modules`, minifying very large generated files, image or asset optimisation plugins processing unchanged files on every build.
- Copying hundreds of megabytes of static assets into the output on every build. Serve them from where they are, or keep them outside the build's public folder and upload only what changed.
- CI. Cache the package manager's store and the build caches between runs, install from the lockfile, and run independent jobs (lint, type check, tests, build) side by side. Measure the queue and checkout time too: a 2 minute build inside a 9 minute pipeline is a pipeline problem.
- Dev server start and hot reload are separate numbers. A slow start is often dependency pre-bundling or a generation step; a slow reload is often a very large module that everything imports.

## 12. Guards for this kind of number

- A count is a better guard than a time, because it does not depend on the machine: the number of queries or subrequests for one request, the number of calls to an expensive function, the size of a response in bytes. Assert it in a test.
- A benchmark test for deterministic code, with a budget about twice the measured value, taking the median of several runs so that one slow run does not fail it:

```js
import { test } from 'node:test';
import assert from 'node:assert/strict';

test('buildIndex stays under its budget for 50,000 rows', () => {
  const rows = makeRows(50_000);
  const times = [];
  for (let i = 0; i < 7; i++) { const t = performance.now(); buildIndex(rows); times.push(performance.now() - t); }
  const median = times.sort((a, b) => a - b)[3];
  assert.ok(median < 40, `median ${median.toFixed(1)} ms, budget 40 ms (measured 18 ms when written)`);
});
```

- For latency, a logged metric per route with an alert on p95 over the target for some minutes. A lab test cannot stand in for production traffic and data.
- For builds and test suites, record the duration per CI run and alert on a step change. A hard time limit on the job catches only the worst case.
- For cold start, a budget on the deployed script size, checked in CI.

## 13. Usual causes

| Symptom | Usual cause | Fix |
|---|---|---|
| One endpoint slow at every load | Serial awaits, a query per row, a slow upstream | Sections 2 and 3; `db-craft` for the query |
| First request slow, the rest fast | Cold start: bundle size, module-scope work, connection setup | Section 4 |
| Every endpoint slow under load, fine alone | Pool exhausted, event loop blocked, a shared lock | Loop delay and pool wait readings; section 8 |
| Slow only for some users | Data size: an unbounded list, a user with 10,000 rows | Limit and paginate; test with the large account |
| Fast server, slow response | Payload size or no compression | Section 5 |
| Latency fine at p50, bad at p99 | Garbage collection pauses, cache misses, cold instances, retries against an upstream | Look at the slow requests' spans, not the average |
| A poll or status endpoint dominates traffic | Clients polling fast, each poll doing several queries | One query per poll, backoff, or push |
| Script time grows faster than its input | A nested lookup | A map or set built once |
| Test suite slow from the first test | Start-up: transform, environment, global setup | Section 10 |
| Build slow with no code change | A step that redoes unchanged work | Section 11 |
