# Perf tuning

A finished performance job is one sentence of the form "X went from A to B under conditions C, because of change D", a check that fails when X drifts back, and a list of what was tried and thrown away. The usual ways it goes wrong: optimising what the code looks like it spends time on instead of what a profiler shows; measuring on a dev server or a fast laptop; keeping a change whose gain is smaller than the run-to-run noise; landing five changes behind one number; and winning by dropping work the product needed.

This skill owns the task end to end: the metric, the measurement harness, profiling, the order of fixes, verification and the guard. Other skills hold the neighbouring material, and it is not repeated here: the review checklist for a diff is in `review-deep` (its performance checklist), first triage of "it is slow" during debugging is in `root-cause`, React re-render and Next.js data-fetching rules are in `react-patterns`, the rules for UI animation are in `motion-craft`, and query plans, indexes and schema are in `db-craft`.

## Workflow

### 1. Name the number

Write this block before reading much code, and show it to the user when any line is a guess. Without a number there is nothing to compare a change against, so do not start optimising until the block is filled in.

```
Slow thing:  opening the map view on a mid-range Android phone
Metric:      time from tap to first rendered frame of the map (performance.mark)
Now:         4.8 s median of 5 cold loads (range 4.5 to 5.3)
Target:      under 2.5 s, because the old list view opens in 2 s and users compare the two
Conditions:  production build, Moto G class phone, Chrome, throttled 4G, cold cache, 2,000 markers
```

Pick the metric from the complaint. The targets are defaults for when the project has none; a target the user or a spec gives wins.

| Complaint | Metric | Default target | Why this target |
|---|---|---|---|
| Page loads slowly | Largest contentful paint; time to first byte; bytes of JS and CSS in the initial load | LCP 2.5 s, TTFB 0.8 s, initial JS 200 kB gzip | The Core Web Vitals "good" line. An app that needs a large engine (3D, maps, editors) cannot meet 200 kB, so take the baseline and state the cut you aim for |
| Canvas or WebGL app starts slowly | Your own mark at the first rendered frame, and at "scene usable" | First frame 3 s, usable 5 s on the target device | Canvas content is invisible to LCP, so the browser's number describes the loading screen |
| A click or keypress lags | Duration of the slowest interaction; long tasks during it | 200 ms to next paint, no task over 50 ms | The "good" line for interaction to next paint |
| Animation, scroll or 3D scene stutters | Frame time at the median and 95th percentile; frames over 33 ms | p95 at 16.7 ms on a 60 Hz screen, about 10 ms of your own work per frame | The browser needs the rest of the frame. State 33.3 ms instead when 30 fps on low-end devices is the agreed goal |
| Memory grows, tab crashes | Heap after garbage collection, DOM node count, GPU resource counts across a repeated action | No growth after the first round; peak under the ceiling for the device class | A phone browser reloads a tab holding a few hundred MB, textures included |
| Endpoint or edge function is slow | Server time at p50, p95 and p99; CPU time for an edge function | p95 200 ms for a read, p99 1 s | Averages hide the slow tail that users report |
| Script, test suite or build is slow | Wall time of the command | Rebuild after an edit 2 s, unit tests 60 s, CI 10 min | Past these, people stop waiting and batch their changes |

When the user only says "it feels slow" or "app bị lag", ask which action on which device, then measure that one action yourself before asking more. Three questions are enough: what did you do, what were you waiting for, and on what device and network. If they cannot say, measure load, one typical interaction and ten seconds of frames, and show them the three numbers.

Conditions are part of the number: device class, network, viewport and device pixel ratio, data size, cold or warm cache, browser, build. Choose the conditions of the users who complained, since a number taken on a fast laptop with a warm cache describes nobody's problem.

### 2. Make the measurement repeatable

1. Measure a production build served the way production serves it (minified, split, compressed). A dev server ships unbundled modules and debug code, so its timings and sizes are not the product's.
2. Fix everything that can vary: viewport and pixel ratio, CPU and network throttle, data set, cache state (a new browser profile for cold), tab in the foreground (background tabs throttle timers and frames), power plugged in, no other heavy process.
3. Run it at least 5 times, 10 when the spread is over 10 percent of the median. Report median, minimum and maximum. For request latency take at least 200 requests and report p50, p95 and p99.
4. Decide what counts as a difference before changing anything. The noise is the baseline's range (maximum minus minimum). A change is real when the two sets of runs do not overlap, or when the medians differ by more than that range. Anything smaller is another sample of the same thing.
5. Save the raw output outside the repository, with the command, the commit and the conditions next to it, so step 5 can rerun exactly this.

```bash
out=$(mktemp -d); git rev-parse HEAD > "$out/commit.txt"
node -e '
const { execSync } = require("node:child_process");
const [cmd, n = 7] = process.argv.slice(1), t = [];
for (let i = 0; i < n; i++) { const s = performance.now(); execSync(cmd, { stdio: "ignore" }); t.push(performance.now() - s); }
t.sort((a, b) => a - b);
console.log(`runs ${t.length}  median ${t[t.length >> 1].toFixed(0)} ms  min ${t[0].toFixed(0)}  max ${t.at(-1).toFixed(0)}`);
' 'npm run build' 5 | tee "$out/build-baseline.txt"
```

Lab numbers (your runs) are for finding and comparing. Field numbers (real users, 75th percentile) say whether users got faster. Report which one each figure is, and never set one against the other.

A headless or virtual-machine browser draws with a software rasteriser. Its frame times and anything else that depends on the GPU are meaningless: in a test of this skill's recipes, cutting draw calls from 1,886 to 2 left such a browser at the same 6 frames per second. Take frame, GPU and texture-memory numbers on a real device of the target class, over remote debugging for a phone. Load, script, layout and heap numbers from a headless run are usable.

### 3. Locate the cost with a profiler

Do not pick a fix from reading the code. Point the tool for the kind of slowness at the reproduction from step 2 and write down the top three costs with their share of the total.

| Kind | Tool and steps | Read in the output | Details |
|---|---|---|---|
| Network and load | Browser Network panel with cache disabled and throttling, or the headless recipe; `curl -w` for one request | Time to first byte; what blocks the first paint; the largest transfers; requests discovered late; `content-encoding` and `cache-control` on each response | `references/web-loading.md` |
| Bundle composition | `scripts/bundle-report.mjs` for sizes and the initial set; the bundler's visualizer for which modules are inside a chunk | Initial JS against lazy JS; code for rarely used views in the initial set; one dependency dominating; duplicates | `references/web-loading.md` |
| Main-thread CPU | Browser Performance panel with 4x CPU throttle, bottom-up view; or a CPU profile saved by script | Long tasks; the functions with the most self time; work repeated per item or per frame | `references/runtime-and-rendering.md` |
| Rendering and layout | The same recording: layout and style recalculation blocks, forced-reflow warnings, layout shifts | Layout count per interaction; reads of geometry after writes inside a loop | `references/runtime-and-rendering.md` |
| GPU and frame time | Frame-time sampler, renderer statistics, and the resolution test that separates CPU-bound from GPU-bound | Draw calls, triangles, drawing-buffer pixels, passes; whether halving resolution halves frame time | `references/runtime-and-rendering.md` |
| Memory | Heap after forced GC and node count over a repeated action; heap snapshot comparison | What grows per round and what retains it | `references/runtime-and-rendering.md` |
| Server or edge | Timing spans around each await, reported in a `Server-Timing` header or a log line; platform CPU and wall time | Cold start against steady state; awaits made one after another; time inside the database or an upstream | `references/server-and-edge.md` |
| Script, tests, build | The runtime's CPU profiler; the test runner's slowest-tests report; the compiler's and bundler's phase timings | The phase or file that takes most of the wall time | `references/server-and-edge.md` |

Read a reference when its row applies. Each one has the commands, how to read the output and the catalogue of usual causes for that kind.

A CPU profile saved as a `.cpuprofile` file (from `node --cpu-prof`, or from the browser over the DevTools protocol) can be read without a GUI. This prints the functions with the most self time:

```js
// node top-self.mjs run.cpuprofile 15
import { readFileSync } from 'node:fs';
const p = JSON.parse(readFileSync(process.argv[2], 'utf8'));
const byId = new Map(p.nodes.map((n) => [n.id, n])), self = new Map();
p.samples.forEach((id, i) => {
  const f = byId.get(id).callFrame;
  const key = `${f.functionName || '(anonymous)'}  ${f.url.split('/').pop()}:${f.lineNumber + 1}`;
  self.set(key, (self.get(key) || 0) + (p.timeDeltas[i] || 0));
});
const total = [...self.values()].reduce((a, b) => a + b, 0);
for (const [key, us] of [...self].sort((a, b) => b[1] - a[1]).slice(0, +process.argv[3] || 15))
  console.log(`${(us / 1000).toFixed(1).padStart(9)} ms ${((100 * us) / total).toFixed(1).padStart(5)}%  ${key}`);
```

Self time names the function to change. A minified production profile gives short names, so profile a build with readable names or source maps when the top entries mean nothing.

`node scripts/bundle-report.mjs dist` reads a build output folder and prints: files and bytes per type (js, css, html, wasm, font, image, model, media, data) as raw, gzip and brotli; the initial load of each top-level HTML page, meaning the scripts, stylesheets and preloads the page references plus their static imports; the largest files; and the largest images by pixel count with their decoded size. Options: `--top 20`, `--entry app/index.html`, `--json`, `--save file.json`; `--help` lists the rest. Text files are measured at gzip 9 and brotli 11, binary files at faster settings (marked `~`), and formats that are already compressed count at their raw size (marked `=`). It reads files on disk and never loads the page, so it cannot see which lazy chunks, fonts, images or data a real visit downloads, what the server actually sends as `Content-Encoding`, which modules are inside a chunk, or what the code costs to parse and run. Its import scan is a regular expression over relative paths. Use the Network panel and the bundler's visualizer for those. A chunk's file name is not its contents: bundlers name a shared chunk after one of the modules in it, and in a trial of this skill a 364 kB chunk named after a 5 kB materials module was almost all rendering library, so making that module lazy moved 12 kB, not 364. Look inside the chunk before predicting a gain.

### 4. Fix the largest cost first, one change at a time

1. Order the costs from step 3 by share. A cost that is 8 percent of the total can return at most 8 percent, however clever the fix, so start with the largest and stop when the target is met.
2. For the chosen cost, prefer the earlier of these: do not do the work; do it less often; do it later or only when asked for; do it somewhere else (a worker, the server, build time); do it faster (algorithm, data structure, format); cache the result. Caching is last because it adds memory and a way to be stale.
3. One change, then step 5, then the next. Two changes behind one measurement cannot be told apart, and one of them is usually doing nothing.
4. Keep each change small enough to revert alone, in its own commit when the user wants commits.

Do not optimise in these cases. Say which applies and stop.

| Situation | Why |
|---|---|
| No measured problem: the number already meets its target | The change costs clarity and buys nothing a user can notice |
| The code is on a cold path: it runs once at start or a few times a session, and the profile shows it under about 5 percent | The upper bound of the gain is below the noise |
| The fix makes the code much harder to read or change for a gain near the noise | It will be maintained far longer than it is measured |
| The slowness is one failing or looping thing, not steady cost | That is a bug. Use `root-cause` |
| The cost is inside a database query | The plan and the schema decide. Use `db-craft` |

### 5. Measure again the same way, then keep or revert

1. Rerun the command from step 2 with the same conditions and number of runs. Cold before and warm after measures the cache.
2. Compare with the rule fixed in step 2. Keep the change when the gain is beyond the noise. Revert it when the gain is inside the noise or negative, even if the code is already written, because code that bought nothing still has to be maintained.
3. Check that nothing else paid for the gain. Run the project's tests, type check and build. Re-read the other metrics from step 1: lazy loading moves cost from load to the first use of the feature, a cache trades memory for time, smaller textures and a lower resolution trade quality for frames. For a rendering change, compare screenshots before and after at the same view.
4. A gain that needed a test to be edited, a validation skipped or stale data served is a behaviour change. Revert it or take it to the user as a decision.
5. Add a line to the attempts log, kept or reverted. Reverted work leaves no trace in history, which is how the same dead idea gets tried again.

### 6. Leave a guard and report

A kept gain without a guard is gone within a few months, because the next feature adds the weight back and nobody is told. Choose the guard that matches how reproducible the number is.

| Number | Guard |
|---|---|
| Bytes (bundle, initial load, an asset) | A size budget that fails the CI build |
| Time of deterministic code (a function, a script, a query count) | A benchmark or count assertion in the test suite, with a budget about twice the measured value so that a busy CI machine does not fail it |
| Page load or interaction in a lab run | A scripted headless run comparing the median of several runs with a budget |
| Anything only real traffic shows (p95 latency, field LCP, memory on real devices) | A logged metric with an alert threshold. How to wire telemetry is in `ship-safely` |

The bundled script is a size guard. Save a baseline once, then fail the build on a budget or on growth:

```bash
node scripts/bundle-report.mjs dist --save perf/size-baseline.json
node scripts/bundle-report.mjs dist --baseline perf/size-baseline.json --max-growth 5% \
  --budget initial-js.gzip=250kB --budget largest-image.raw=1MB
```

It exits 1 when a budget is exceeded or when a total grew by more than `--max-growth` in gzip bytes, and 0 otherwise. Budget keys are `total`, a type name, `largest-` plus a type, `initial`, `initial-js` or `initial-css`, each followed by `.raw`, `.gzip` or `.brotli`. Content hashes in file names are ignored when two builds are compared.

Report in this shape:

```
Metric:      tap to first frame of the map view, mid-range Android, throttled 4G, cold cache
Before:      4.8 s median of 5 (4.5 to 5.3)        After: 2.3 s median of 5 (2.1 to 2.6)
Kept:        1. marker editor split out of the initial chunk: initial JS 610 kB to 380 kB gzip, 4.8 s to 3.4 s
             2. base map texture 8192 px to 4096 px on phones: 3.4 s to 2.3 s, GPU memory 179 MB to 45 MB
Reverted:    preconnect to the tile host (2.3 s to 2.3 s, inside noise)
Guard:       bundle-report budget initial-js.gzip=400kB in CI; first-frame mark logged, alert at p75 over 3 s
Other:       tests and build green; screenshot of the map view compared, no visible change at phone size
Not measured: iOS Safari; frame time while panning (target was load only)
```

## Reference files

- `references/web-loading.md`: what blocks first render, the verified measurement recipes (in-page observers, a headless run with throttling, header checks), bundle analysis and code splitting per bundler, images, fonts, large binary assets, caching and compression headers, third-party scripts. Read it for any load-time or download-size task.
- `references/runtime-and-rendering.md`: main-thread work, long tasks, layout thrash and workers; canvas, WebGL and three.js-style scenes (frame sampler, renderer statistics, resolution caps, instancing, texture memory arithmetic, the frame loop, disposal); memory and leak hunting. Read it for a slow interaction, dropped frames or growing memory.
- `references/server-and-edge.md`: endpoint and edge-function latency, timing instrumentation, serial against parallel calls, caching layers, queues, load testing, and slow scripts, test suites and builds. Read it for anything that is slow without a browser involved.
- `scripts/bundle-report.mjs`: the size report and budget check described in steps 3 and 6. Node standard library only. Run it at step 2 for a size baseline, at step 5 with `--baseline`, and in CI as the guard.

## Done when

- The metric, its value before, the target with its reason and the conditions were written down before the first change.
- Before and after were measured with the same command and conditions, several runs each, and both medians and ranges are in the report.
- Each kept change was located by a profiler or a size report, measured alone, and beat the noise. Changes inside the noise were reverted and are listed.
- Tests, type check and build pass, and the other metrics and the visual result were checked for a cost moved elsewhere.
- A guard exists (budget check, benchmark test or alerting metric) and was seen failing once, by tightening the budget or undoing the fix.
- The report says which numbers are lab and which are field, on what device, and what was not measured. GPU and frame numbers come from a real device, or the report says they were not taken.
