# Performance checklist for review

What to look for when a change touches data access, caching, loading or rendering, and how to judge a change that claims to make something faster. React-specific rendering and data-fetching patterns are in `react-patterns`; this file stays framework-neutral.

## Contents

- Two rules before anything else
- Thresholds and budgets
- Judging an optimization: keep or revert
- Backend: queries
- Backend: indexes and query plans
- Backend: connection pools
- Backend: caching
- Backend: API handlers
- Frontend: images
- Frontend: JavaScript and the main thread
- Frontend: fonts and CSS
- Frontend: network and rendering
- Patterns common in generated code
- Where to measure, by symptom
- Anti-pattern table

## Two rules before anything else

**Do not report a number you did not measure.** Reading source cannot produce a load time or an interaction delay. A finding from static review is labelled "potential impact" and describes the mechanism ("one query per row"). When numbers exist, say where each came from: field data from real users, a lab run, or a local trace. Field and lab values are not interchangeable; presenting one as the other is a form of fabrication.

**Do not ask for optimization without evidence of a problem.** Flag structural mistakes that scale badly (a query in a loop, an unbounded list). Do not ask for memoization, caching or micro-tuning on a path nobody has shown to be slow; it adds code that must be maintained and often a staleness bug.

Identify the stack before recommending anything stack-specific. Advice for one framework applied to another is noise.

## Thresholds and budgets

Core Web Vitals, at the 75th percentile of real users:

| Metric | Good | Needs work | Poor |
|---|---|---|---|
| Largest contentful paint | 2.5 s or less | up to 4.0 s | over 4.0 s |
| Interaction to next paint | 200 ms or less | up to 500 ms | over 500 ms |
| Cumulative layout shift | 0.1 or less | up to 0.25 | over 0.25 |

Working budgets to review against when the project has none of its own:

| Item | Budget |
|---|---|
| Initial JavaScript | under 200 KB gzipped |
| CSS | under 50 KB gzipped |
| An above-the-fold image | under 200 KB |
| Fonts, total | under 100 KB |
| API response, p95 | under 200 ms |
| Time to first byte | under 800 ms |
| A main-thread task | under 50 ms |

Use percentiles for latency, never averages; an average hides the slow tail that users complain about.

## Judging an optimization: keep or revert

A change made for speed is a hypothesis until it is re-measured. Check that the author:

- measured a baseline before the change, with the command and conditions recorded
- re-measured the same way: same command, same data, same cache state. Cold cache before and warm cache after measures the cache
- changed one thing per measurement, so the result can be attributed
- compared the gain with run-to-run variance. A 3 percent gain inside plus or minus 5 percent noise is a different sample, not a gain

| Result against baseline | Action |
|---|---|
| Clearly beyond noise, tests green | Keep; put the before and after numbers in the commit message |
| Within noise | Revert |
| Worse | Revert |
| Better, but a test went red or was edited to pass | Revert; it is a regression that looks like a win |

Neutral means revert. Code that bought nothing still has to be maintained. A "win" achieved by dropping work the product needs (skipping validation, caching something that must be fresh, removing a load-bearing `await`) is a correctness bug.

Ask for a short log of attempts, including the reverted ones, in the description: idea, baseline and result, verdict, reason. Reverted work leaves no trace in history, which is how the same dead idea gets tried again.

A kept optimization should come with a guard on the metric that justified it: a budget check in CI for reproducible numbers, or monitoring on the field metric.

## Backend: queries

- [ ] No query inside a loop over rows (the N+1 pattern). Fetch the relation in the same query with a join or include, or batch by a list of IDs.
- [ ] Every list endpoint has a limit and a stable order. No fetch-everything-then-filter in application code.
- [ ] Only needed columns are selected on hot paths.
- [ ] Bulk operations replace loops of single writes.
- [ ] Long transactions do not hold locks across network calls.

```ts
// Finding: one extra query per task
const tasks = await db.tasks.findMany();
for (const task of tasks) task.owner = await db.users.findUnique({ where: { id: task.ownerId } });

// Fix
const tasks = await db.tasks.findMany({ include: { owner: true }, take: 20, orderBy: { createdAt: 'desc' } });
```

## Backend: indexes and query plans

"Add an index" is a guess; the query plan is the measurement. A change that adds an index should show the plan before and after.

Reading `EXPLAIN ANALYZE` output:

| What appears | What it means | Fix |
|---|---|---|
| Sequential scan on a large table where an index was expected | No usable index for this predicate | Index for the query's shape |
| Estimated rows off from actual by ten times or more | Stale statistics; the planner is choosing blind | Refresh statistics (`ANALYZE`) before touching indexes |
| A sort step above the scan | The index covers the filter but not the ordering | Composite index that includes the sort column |

- [ ] Composite index columns are ordered equality first, then range or sort: `(owner_id, created_at DESC)` for `WHERE owner_id = ? ORDER BY created_at DESC`.
- [ ] The plan was re-checked after the change. An index that did not change the plan is reverted; it still taxes every write.
- [ ] A covering index was considered for a hot read path.
- [ ] Unused and duplicate indexes are dropped.

Cases where a plain index does not help:

| Situation | Why | What does help |
|---|---|---|
| Filtering on the dominant value of a low-selectivity column (95 percent of rows are `active`, query asks for `active`) | A sequential scan is cheaper | Nothing; for the rare value, a partial index |
| Leading wildcard, `LIKE '%term'` | A B-tree needs a prefix | Trigram or full-text index |
| A function applied to the column, `WHERE lower(email) = ?` | The column index is unusable | An index on the expression |
| Write-heavy table | Each index is paid on every insert and update | Measure the write cost before adding |

## Backend: connection pools

The signature of pool exhaustion: every endpoint slows at the same moment, time is spent waiting for a connection rather than executing, and the database shows mostly idle sessions.

- [ ] One pool per process. Not one per request or per module.
- [ ] Number of instances times pool maximum stays below the database's connection limit.
- [ ] A connection timeout is set, so exhaustion fails fast instead of queueing without bound.
- [ ] Exhaustion was diagnosed before the pool was resized: long transactions, a missing `await`, clients never released. A bigger pool only moves the queue into the database, where it is harder to see.
- [ ] With an unbounded number of instances (serverless, autoscaling), a multiplexing proxy sits in front of the database instead of a larger pool.

## Backend: caching

Cache what is expensive to produce and read far more often than it changes. Caching an already-fast call adds a hop and a staleness bug in exchange for nothing.

- [ ] The cached call was measured as expensive first.
- [ ] The key contains every input the response varies on: tenant, viewer, locale, permissions, feature flags. A key that omits the viewer serves one user's data to another, and it ships as a performance improvement.
- [ ] One invalidation strategy is chosen and stated:

| Strategy | Trade-off |
|---|---|
| Time to live | Simplest; staleness up to the TTL, so the acceptable window must be written down |
| Event or tag based | Fresh on write, but writers must know what to invalidate |
| Versioned keys | Never invalidate, just stop reading old keys; costs memory until eviction |

- [ ] The layer is deliberate: in-process (per instance, instances drift apart), shared store (all instances agree, one more network hop and service), or CDN (public responses only, and assume a bad response cannot be recalled quickly).
- [ ] Hot keys are protected against a stampede, where a key expires and every concurrent request recomputes it at once. Serve stale while one request refreshes, or coalesce misses behind a single in-flight promise:

```ts
const inFlight = new Map<string, Promise<unknown>>();

function loadOnce<T>(key: string, load: () => Promise<T>): Promise<T> {
  const pending = inFlight.get(key) as Promise<T> | undefined;
  if (pending) return pending;
  const started = load().finally(() => inFlight.delete(key));
  inFlight.set(key, started);
  return started;
}
```

- [ ] "Not found" results are cached too, with a shorter TTL than hits; an origin error is never cached as a miss.
- [ ] The cache has an eviction policy and a size ceiling. An unbounded cache is a memory leak.
- [ ] Nothing is cached whose staleness is a correctness bug: balances, permissions, stock at checkout.
- [ ] Hit rate is observable. A cache nobody measures is an assumption.

Write patterns, for when the change introduces one: cache-aside is the default (the application reads the cache, loads on a miss and populates); write-through keeps reads fresh at the cost of slower writes; write-behind speeds writes but loses data if the cache dies before flushing, so it needs a durability argument.

## Backend: API handlers

- [ ] No heavy synchronous computation in a request handler; a CPU-bound loop blocks every other request on the same thread.
- [ ] Independent awaits run concurrently rather than one after another.
- [ ] Responses are compressed, and payloads carry only what the client uses.
- [ ] No regular expression with nested quantifiers on user input (catastrophic backtracking).

## Frontend: images

- [ ] Every image and `<source>` declares `width` and `height`, so space is reserved and layout does not shift.
- [ ] The largest above-the-fold image has `fetchpriority="high"` and is not lazy-loaded.
- [ ] Images below the fold have `loading="lazy"` and `decoding="async"`.
- [ ] Modern formats (AVIF, WebP) with a fallback, and `srcset` plus `sizes` so small screens get small files.

```html
<img src="/hero-1200.webp"
     srcset="/hero-800.webp 800w, /hero-1200.webp 1200w, /hero-1600.webp 1600w"
     sizes="(max-width: 1200px) 100vw, 1200px"
     width="1200" height="600" fetchpriority="high" alt="Team at work">

<img src="/chart.webp" width="800" height="400" loading="lazy" decoding="async" alt="Monthly totals">
```

## Frontend: JavaScript and the main thread

- [ ] Routes and heavy, rarely used features are loaded with dynamic `import()`. Modern bundlers already tree-shake named ESM imports, so rewriting import styles rarely helps; splitting does.
- [ ] No blocking script in `<head>`; use `defer` or `async`.
- [ ] Long tasks are broken up so input can be handled between chunks. This is the main lever for interaction delay:

```js
const yieldToMain = () => (globalThis.scheduler?.yield ? scheduler.yield() : new Promise((r) => setTimeout(r, 0)));

for (const [i, item] of items.entries()) {
  process(item);
  if (i % 50 === 49) await yieldToMain();
}
```

- [ ] Work that does not affect the response to an interaction (analytics, logging) is deferred out of the event handler.
- [ ] Heavy computation runs in a worker.
- [ ] Third-party scripts are loaded async, sized, and placed behind a lightweight facade when heavy (chat widgets, video embeds).
- [ ] Scroll and resize listeners are passive and throttled.

## Frontend: fonts and CSS

- [ ] A system font stack was considered first. Otherwise: two or three families at most, WOFF2 only, self-hosted, subsetted.
- [ ] A variable font replaces several weight files where several are needed.
- [ ] The font used by the largest paint is preloaded (`<link rel="preload" as="font" type="font/woff2" crossorigin>`).
- [ ] `font-display: swap`, or `optional` for non-critical faces, so text is not invisible while fonts load.
- [ ] Fallback font metrics are adjusted (`size-adjust`, `ascent-override`) to limit the shift on swap.
- [ ] Critical CSS is inlined or preloaded; non-critical CSS does not block rendering.

## Frontend: network and rendering

- [ ] Static assets have content-hashed filenames and a long `max-age` with `immutable`.
- [ ] Known origins are preconnected; no avoidable redirects; HTTP/2 or later.
- [ ] No layout thrashing: layout reads and writes are batched, not interleaved in a loop.
- [ ] Animations use `transform` and `opacity`. Motion design itself is `motion-craft` territory.
- [ ] Long lists are virtualized.
- [ ] Off-screen sections use `content-visibility: auto` with `contain-intrinsic-size`.
- [ ] Back and forward cache stays usable: no `unload` handlers, no `Cache-Control: no-store` on HTML.
- [ ] Listeners, timers and subscriptions are cleaned up; otherwise memory grows until the tab dies.

## Patterns common in generated code

These appear often in code written quickly or by a model, and are worth a deliberate look:

- Sequential `await`s for independent calls where they could run together.
- Fetching more than is used "just in case"; the same request issued from several components with no deduplication.
- Memoization wrapped around everything. It has a cost of its own and hides the real cause.
- The same state duplicated in two places and synced by an effect.
- Effects or watchers with broad dependencies that fire far more often than needed.
- A cache added in front of a call that was never measured.

## Where to measure, by symptom

| Symptom | Measure first |
|---|---|
| Slow first load | Time to first byte (DNS, connection, server wait), then bundle size, then render-blocking resources |
| Slow largest paint | Size and priority of the largest element, usually an image; the network waterfall |
| Layout shifts | Images and embeds without dimensions, late-injected content, font swap |
| Sluggish interaction | Long tasks in a trace, taken with CPU throttling at 4 to 6 times to approximate a mid-range phone |
| One slow endpoint | Its queries and their plans |
| All endpoints slow together | Pool waits, memory, CPU, a shared dependency |
| Intermittent slowness | Lock contention, garbage collection, an external service |
| Memory growth | Heap snapshots over time: retained listeners, unbounded caches |

## Anti-pattern table

| Anti-pattern | Effect | Fix |
|---|---|---|
| Query per row | Database load grows with result size | Join, include or batch |
| Unbounded list | Memory exhaustion, timeouts | Limit and stable order |
| Index added without a plan | Write cost paid, read gain unproven | Plan before and after; revert if unchanged |
| Pool per request | Connection limit exhausted under load | One pool per process; proxy for serverless |
| Cache key without the viewer | Cross-user data exposure | Key on every input the response varies on |
| Unbounded cache | Memory leak | Eviction policy and ceiling |
| Hot key stampede | Origin overloaded at expiry | Coalesce or serve stale while refreshing |
| Interleaved layout reads and writes | Dropped frames | Batch reads, then writes |
| Images without dimensions | Layout shift | `width` and `height` |
| Lazy-loaded hero image | Late largest paint | High fetch priority, no lazy loading |
| One large bundle | Slow to interactive | Split by route and feature |
| Long main-thread task | Slow response to input | Yield, defer or move to a worker |
| Optimization kept without re-measurement | Complexity with no return | Keep-or-revert rule |
