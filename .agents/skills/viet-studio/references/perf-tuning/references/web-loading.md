# Web loading: what a visit downloads and what it waits for

Read this at steps 2 to 4 of the workflow for any load-time or download-size task. It applies to any web app, whatever the framework. React and Next.js specifics (server components, suspense boundaries, barrel imports) are in `react-patterns`; the checklist form of these rules, for reviewing a diff, is in `review-deep`.

## Contents

1. What a load waits for
2. Measurement recipes
3. Reading the result
4. Bundle analysis and code splitting
5. Images
6. Fonts
7. Large binary assets: models, textures, data files, video
8. Caching and compression headers
9. Third-party scripts
10. Usual causes

## 1. What a load waits for

A first visit pays for these in order. Find the stage that holds the largest share before touching any of them.

| Stage | What blocks | How to see it |
|---|---|---|
| Connection | DNS, TCP, TLS to each new origin. Every extra origin (font host, API host, CDN) pays it again | `curl -w` timings; connection bars in the Network panel |
| HTML | Time to first byte: redirects, server work, cold start | `ttfb` in the recipe below. Server causes are in `references/server-and-edge.md` |
| Render-blocking resources | Every stylesheet in the head, every script without `defer`, `async` or `type="module"`, and a stylesheet on another origin (a hosted font stylesheet) | `renderBlockingStatus` in resource timing; first paint cannot be earlier than the last of these |
| Initial JavaScript | Download, parse, compile and run of the entry module and everything it imports statically | `scripts/bundle-report.mjs` for bytes, a CPU profile for run time |
| The largest element | The hero image, the first screen of text waiting for a font, or for a canvas app the first frame, which waits for the engine, shaders and first textures | LCP element in the recipe; your own mark for a canvas |
| Data | Requests the code makes after it starts, one after another when each waits for the last | The waterfall: a staircase means a chain |

Two rules follow. A resource the browser can find in the HTML starts earlier than one found by running JavaScript, so anything needed for the first screen should be referenced in the HTML (a tag or a preload). And the cheapest byte is the one not requested in the initial load, so the first question for each large item is whether the first screen needs it.

## 2. Measurement recipes

All of these were run against a test page in headless Chromium before being written down. Numbers after each are what they returned there, to show the shape of the output.

### In-page probe

Inject this before any page script (a script tag at the top of the head in a test build, or an init script from a headless driver). It collects the paint and responsiveness entries the browser already records.

```js
(() => {
  const m = (window.__perf = { lcp: 0, lcpElement: '', cls: 0, longTasks: [], interactions: [] });
  const watch = (type, each, extra) => {
    try { new PerformanceObserver((list) => list.getEntries().forEach(each)).observe({ type, buffered: true, ...extra }); } catch { /* entry type not supported here */ }
  };
  watch('largest-contentful-paint', (e) => { m.lcp = Math.round(e.startTime); m.lcpElement = (e.element ? e.element.tagName.toLowerCase() : '?') + (e.url ? ' ' + e.url : ''); });
  watch('layout-shift', (e) => { if (!e.hadRecentInput) m.cls += e.value; });
  watch('longtask', (e) => m.longTasks.push({ at: Math.round(e.startTime), ms: Math.round(e.duration) }));
  watch('event', (e) => {
    if (e.interactionId) m.interactions.push({ type: e.name, ms: e.duration, inputDelay: Math.round(e.processingStart - e.startTime), handlers: Math.round(e.processingEnd - e.processingStart) });
  }, { durationThreshold: 16 });
  window.__perfSummary = () => {
    const nav = performance.getEntriesByType('navigation')[0];
    const res = performance.getEntriesByType('resource');
    const paint = performance.getEntriesByName('first-contentful-paint')[0];
    return {
      ttfb: Math.round(nav.responseStart), fcp: paint ? Math.round(paint.startTime) : null, lcp: m.lcp, lcpElement: m.lcpElement,
      domContentLoaded: Math.round(nav.domContentLoadedEventEnd), load: Math.round(nav.loadEventEnd),
      cls: +m.cls.toFixed(4), longTasks: m.longTasks.length, blockingMs: m.longTasks.reduce((a, t) => a + Math.max(0, t.ms - 50), 0),
      requests: res.length + 1, transferKB: +((nav.transferSize + res.reduce((a, r) => a + r.transferSize, 0)) / 1000).toFixed(1),
      slowestInteraction: m.interactions.reduce((a, i) => (!a || i.ms > a.ms || (i.ms === a.ms && i.handlers > a.handlers) ? i : a), null),
    };
  };
})();
```

Returned on the test page: `{ ttfb: 9, fcp: 225, lcp: 343, lcpElement: 'img http://127.0.0.1:4179/hero.svg', domContentLoaded: 220, load: 328, cls: 0.0195, longTasks: 1, blockingMs: 137, requests: 2, transferKB: 24.9 }`, and after a click on a button with a 120 ms handler, `slowestInteraction: { type: 'click', ms: 128, inputDelay: 2, handlers: 121 }`.

What the fields mean and where they mislead:

- `lcp` is the last candidate seen so far. Read it after the page has settled and before any input, since the browser stops reporting at the first interaction.
- A `<canvas>` is not an LCP candidate, and neither is an image with almost no detail (a flat colour placeholder). For a canvas or WebGL app, `lcp` describes the loading screen. Add your own marks and read those:

```js
performance.mark('scene:first-frame');            // right after the first render call
performance.measure('scene:boot', { start: 0, end: 'scene:first-frame' });
performance.getEntriesByName('scene:boot')[0].duration;   // ms since navigation start
```

- `cls` here is the sum of all shifts. The official metric takes the worst burst, so on a long session this sum reads higher.
- `blockingMs` is the part of each long task beyond 50 ms, summed: a lab stand-in for how unresponsive the page was while loading.
- `transferKB` counts bytes over the wire. Cross-origin resources report 0 unless that origin sends `Timing-Allow-Origin`, so a page with many third-party requests reads low.
- `slowestInteraction` splits one interaction into waiting for the main thread (`inputDelay`), your handlers (`handlers`) and the rest up to the next paint. The `event` and `longtask` entry types exist in Chromium; other engines may return nothing, which the `try` allows for.

### Headless run with throttling, several runs

Any driver that speaks the Chrome DevTools Protocol works. This is Playwright; `probe.js` is the file above.

```js
import { chromium } from 'playwright';
import { readFileSync } from 'node:fs';

const url = process.argv[2];
const probe = readFileSync(new URL('./probe.js', import.meta.url), 'utf8');
const median = (a) => [...a].sort((x, y) => x - y)[a.length >> 1];
const browser = await chromium.launch();

async function coldLoad() {
  const context = await browser.newContext({ viewport: { width: 412, height: 915 }, deviceScaleFactor: 2 }); // new context: empty cache
  const page = await context.newPage();
  await page.addInitScript(probe);
  const cdp = await context.newCDPSession(page);
  await cdp.send('Emulation.setCPUThrottlingRate', { rate: 4 });            // about a mid-range phone
  await cdp.send('Network.enable');
  await cdp.send('Network.emulateNetworkConditions', { offline: false, latency: 150, downloadThroughput: 1.6e6 / 8, uploadThroughput: 750e3 / 8 });
  await page.goto(url, { waitUntil: 'load' });
  await page.waitForTimeout(1500);                                          // let late paints and shifts land
  const result = await page.evaluate(() => window.__perfSummary());
  await context.close();
  return result;
}

const runs = [];
for (let i = 0; i < 5; i++) runs.push(await coldLoad());
for (const key of ['ttfb', 'fcp', 'lcp', 'load', 'blockingMs', 'cls']) {
  const v = runs.map((r) => r[key]);
  console.log(key.padEnd(11), 'median', median(v), 'min', Math.min(...v), 'max', Math.max(...v));
}
await browser.close();
```

Returned on the test page: `lcp median 421 min 417 max 441`, `blockingMs median 146 min 145 max 147`.

Checked while testing, and worth knowing:

- CPU throttling works as stated: a fixed loop took 92 ms unthrottled and 372 ms at rate 4.
- Network throttling delayed fetches and subresources (a 5 ms fetch took 157 ms with 150 ms latency), but the document request itself was not delayed in that run (`ttfb` stayed at 3 ms). Confirm the throttle by timing one fetch, and do not read a throttled `ttfb` as a server number. Take TTFB from `curl` or from field data.
- Throughput values are bytes per second. The figures above are 1.6 Mbit/s down and 750 kbit/s up, a slow 4G profile.
- For a warm-cache number, load twice in the same context and read the second.
- A trace for the Performance panel: `await browser.startTracing(page, { path: 'trace.json' })`, do the action, `await browser.stopTracing()`, then load the file in the panel. A CPU profile: send `Profiler.enable` and `Profiler.start` over the CDP session, do the action, send `Profiler.stop` and write its `profile` to a `.cpuprofile` file.
- Lighthouse runs a similar throttled load and adds an audit list. It is a fine second opinion; check its `--help` for the current flags, and compare medians of several runs, since single scores move by several points.

### One request from the command line

```bash
curl -s -o /dev/null -H 'Accept-Encoding: br, gzip' \
  -w 'dns %{time_namelookup}  connect %{time_connect}  tls %{time_appconnect}  first-byte %{time_starttransfer}  total %{time_total}  bytes %{size_download}  http %{http_version}\n' \
  https://example.com/
```

Times are seconds since the start, so server wait is `first-byte` minus `tls` (or minus `connect` over plain HTTP). Run it five times. `bytes` is the compressed size when the server compressed.

### The resource list, largest first

Paste in the console after a load, or evaluate from the driver:

```js
performance.getEntriesByType('resource')
  .map((r) => ({ url: r.name.split('/').pop().slice(0, 50), kB: +(r.transferSize / 1000).toFixed(1), decodedKB: +(r.decodedBodySize / 1000).toFixed(1),
                 start: Math.round(r.startTime), end: Math.round(r.responseEnd), blocking: r.renderBlockingStatus, type: r.initiatorType }))
  .sort((a, b) => b.kB - a.kB).slice(0, 15);
```

`kB` close to `decodedKB` on a text resource means it was sent uncompressed. A large `start` on something the first screen needs means it was discovered late.

## 3. Reading the result

| What you see | It points to |
|---|---|
| `ttfb` is most of `lcp` | The server, a redirect chain or a cold start. See `references/server-and-edge.md` |
| `fcp` far after `ttfb`, few bytes | Render-blocking CSS or scripts, often on another origin |
| `fcp` early, `lcp` late | The largest element arrives late: an unprioritised image, a font, or content rendered only after JavaScript and data |
| `load` and `blockingMs` both large | Too much JavaScript executed at start. Go to section 4 and to a CPU profile |
| Fast on cable, slow when throttled | Bytes. Sections 4 to 8 |
| Fast cold, no faster warm | Caching headers are missing or wrong. Section 8 |
| First visit fine, a later view slow to open | A lazy chunk or asset fetched on demand. Preload it on intent (hover, the step before) |

## 4. Bundle analysis and code splitting

Start with bytes per chunk and the initial set:

```bash
node scripts/bundle-report.mjs dist --top 20
```

The "Initial load" block lists what the HTML references and what those modules import statically. That set is downloaded and executed before the app's first line of logic finishes. Then find out what is inside the largest initial chunks, which the script cannot see:

| Bundler | How to see the modules in a chunk |
|---|---|
| Vite, Rollup | `rollup-plugin-visualizer` as a plugin writes a treemap; the build log already lists every chunk with its gzip size |
| webpack | Write the stats file (`webpack --profile --json > stats.json`) and open it with `webpack-bundle-analyzer` |
| esbuild | `--metafile=meta.json`, and `--analyze` prints the largest inputs per output |
| Any, with source maps | `source-map-explorer 'dist/assets/*.js'` attributes bytes to source files |

Plugin options and flags change between major versions; check the tool's `--help` or README before relying on one.

What to look for, and the fix for each:

- A view or feature most visits never open, sitting in the initial set. Load it with a dynamic `import()` at the point of use. One static import anywhere in the entry's graph keeps the whole module in the initial load, and its data with it, so check the entry file's import list first.

```ts
// before: the editor and its 130 kB catalogue are parsed on every visit
import { openEditor } from './editor';
button.onclick = () => openEditor(item);

// after: fetched on first use, and warmed when the pointer gets near
const loadEditor = () => import('./editor');
button.onpointerenter = () => void loadEditor();
button.onclick = async () => (await loadEditor()).openEditor(item);
```

- A data table (catalogue, translations, long text) compiled into JavaScript. As JSON fetched on demand it does not block parsing, and it is cached apart from the code.
- One library taking a large share for a small job. Import the submodule you use, replace it, or write the ten lines.
- The same library twice (two versions, or an ESM and a CommonJS build). Deduplicate in the package manager and check the lockfile.
- Polyfills and transforms for browsers the project does not support. Raise the build target.
- WebAssembly and worker scripts fetched at start for a feature used later. Create the worker or instantiate the module when the feature starts.

Splitting vendor code into its own chunk does not reduce initial bytes. It helps caching, because the vendor chunk survives app releases. Preload hints for chunks (`modulepreload`) make the initial set download in parallel, and they also make everything listed part of the initial load, so a lazy chunk must not appear there.

After each change, rerun the report with `--baseline` and confirm that the initial set shrank and that the lazy chunk exists as its own file.

## 5. Images

Decide by measurement which images are oversized. This lists each loaded image with the ratio between its real width and the pixels it covers:

```js
[...document.images].filter((i) => i.naturalWidth).map((i) => ({
  src: i.currentSrc.split('/').pop(), natural: `${i.naturalWidth}x${i.naturalHeight}`,
  shown: `${Math.round(i.clientWidth * devicePixelRatio)}x${Math.round(i.clientHeight * devicePixelRatio)}`,
  ratio: +(i.naturalWidth / (i.clientWidth * devicePixelRatio || 1)).toFixed(2),
})).sort((a, b) => b.ratio - a.ratio);
```

A ratio over about 1.5 is wasted download and decode. In order of usual gain:

1. Serve the size that is displayed: `srcset` with `sizes`, or resized files per breakpoint.
2. Use a modern format: AVIF or WebP for photos, SVG for flat artwork. Re-encode from the original, not from a JPEG.
3. Give the largest above-the-fold image `fetchpriority="high"`, put it in the HTML, and do not lazy-load it.
4. Add `loading="lazy"` and `decoding="async"` to everything below the fold, and `width` and `height` to every image so the layout does not shift.

Disk size and memory are different numbers. A decoded image costs width times height times 4 bytes whatever the file size: the report's image table shows this, and a 250 kB file can be 134 MB decoded. Images drawn into a canvas or uploaded as textures are covered in `references/runtime-and-rendering.md`.

## 6. Fonts

- A font stylesheet on another origin is a render-blocking request to a new connection, followed by font files from a third. Self-host the files (WOFF2) and declare them in your own CSS to remove both connections.
- Preload only the one or two files the first screen uses: `<link rel="preload" as="font" type="font/woff2" href="..." crossorigin>`. The `crossorigin` attribute is needed even on the same origin, or the font is fetched twice.
- `font-display: swap` shows fallback text at once; `optional` avoids the swap shift for a non-critical face.
- Subset to the scripts the site uses. Vietnamese text needs more than basic Latin: Latin Extended Additional (U+1EA0 to U+1EF9), the letters ă, đ, ĩ, ũ, ơ and ư (U+0102-0103, U+0110-0111, U+0128-0129, U+0168-0169, U+01A0-01A1, U+01AF-01B0), the combining marks U+0300 to U+0309 and U+0323, and the đồng sign U+20AB. A subset that drops them makes the browser fall back glyph by glyph, which looks broken and costs a second font.
- Count families and weights. Each is a file; a variable font can replace several weights.
- Measure the effect in `fcp` and `cls`, since fonts usually cost render delay and shift more than bytes.

## 7. Large binary assets: models, textures, data files, video

A build folder can hold hundreds of megabytes of which a visit needs a few. The questions, in order:

1. Is it fetched before it is needed? Search the entry code for loads at module scope and during start-up. Fetch on entering the view that uses it, with a low-detail stand-in while it arrives (a small texture first, the full one when the camera gets close).
2. Is it sent compressed? Check the response, not the file:

```bash
curl -s -o /dev/null -D - -H 'Accept-Encoding: br, gzip' https://example.com/data/particles.bin | grep -i -E 'content-(encoding|length|type)|cache-control|accept-ranges'
```

Many servers and CDNs compress by content type and skip `application/octet-stream`, so a custom `.bin` or a `.glb` goes out raw. The report's gzip column shows what compression would save: a file of 16-bit or float samples often shrinks by half or more, and one that is already entropy-coded does not shrink at all. Fixes: precompress at build time and serve with the right `Content-Encoding`, configure the host to compress that type, or make the format itself smaller.
3. Is the format the compact one? Geometry: Draco or meshopt compression, quantised attributes. Textures inside a model: often the bulk of the file, embedded as PNG; convert to WebP, or to KTX2 when GPU memory matters. Numeric data: 16-bit integers with a scale factor in place of 32-bit floats, delta-encoded when values vary smoothly. Video: a streaming rendition, not a download.
4. Is all of it needed? A file read in parts (a tile pack, a time series, a long video) should be fetched by HTTP range. Confirm the server supports it: `curl -s -o /dev/null -w '%{http_code}\n' -H 'Range: bytes=0-99' URL` must print 206. Ranged reads address bytes of the stored file, so store such a file without transport compression and make the format compact instead.
5. Is it cached? Large static assets need the immutable caching in section 8, and a file name or query that changes when the content does.
6. Does decoding block the main thread? Decompress and parse in a worker, and decode images with `createImageBitmap`.

Useful when the heavy part is glTF: `gltf-transform inspect model.glb` prints what a model contains by size, and the same tool and `gltfpack` can compress geometry and resize or convert textures. Check each tool's `--help` for the commands in your version.

## 8. Caching and compression headers

Check what is sent, for the HTML, one hashed asset and one unhashed asset:

```bash
for u in / /assets/app-3f9a1c2e.js /textures/ground.webp; do
  echo "$u"; curl -s -o /dev/null -D - -H 'Accept-Encoding: br, gzip' "https://example.com$u" | grep -i -E '^(cache-control|content-encoding|etag|age|cf-cache-status|x-cache)'
done
```

| Resource | Header | Why |
|---|---|---|
| Files with a content hash in the name | `Cache-Control: public, max-age=31536000, immutable` | The name changes when the content does, so the browser never needs to ask again |
| HTML | `Cache-Control: no-cache` (revalidate every time) | It names the current hashed files; a stale copy points at old ones |
| Unhashed static files (copied as they are into the output) | A version in the path or query plus the long lifetime, or a short `max-age` with an `ETag` | Without a version in the URL a long lifetime serves the old file after a release; with revalidation every visit pays a round trip per file |
| API responses | See `references/server-and-edge.md` | |

Text responses (HTML, JS, CSS, JSON, SVG, WASM) should arrive with `content-encoding: br` or `gzip`. The report's brotli column is the quality-11 size a build-time precompression step reaches; a server compressing on the fly uses a faster setting and lands a little above it.

A service worker cache sits in front of all of this. A cache-first rule on unhashed URLs keeps serving the old file until the cache name is bumped, so when a fix "does not show up", unregister the worker before believing any measurement.

## 9. Third-party scripts

Measure what each costs by removing it. In the Network panel block the host and reload, or in a headless run:

```js
await page.route(/analytics\.example\.com|widget\.example\.net/, (route) => route.abort());
```

The difference in `lcp`, `blockingMs` and transfer size between the two runs is that script's price. Then, by size of effect: remove it; load it after the first interaction or when the browser is idle; put a static placeholder in front of a heavy embed (video player, chat, map) and load the real one on click; self-host it to save the connection; add `async` or `defer` so it stops blocking the parser.

## 10. Usual causes

| Symptom | Usual cause | Fix |
|---|---|---|
| Large initial JS | Rarely used views and their data imported statically by the entry file | Dynamic `import()` at the point of use |
| First paint waits on another origin | Hosted font stylesheet or a script in the head | Self-host; `defer` |
| Late LCP image | Lazy-loaded, set from JavaScript, or a CSS background | Put it in the HTML with high fetch priority |
| Text appears late or jumps | Font not preloaded, no `font-display`, fallback metrics far from the web font | Preload, `swap` or `optional`, adjust fallback metrics |
| Every visit re-downloads assets | No long cache lifetime on hashed files, or unhashed files with revalidation only | Section 8 |
| Large binary sent raw | Host does not compress its content type | Precompress, or a more compact format |
| Megabytes fetched before the first frame | Assets for every view loaded at start-up | Load per view, small stand-in first |
| Staircase of requests | Each fetch starts when the last one finishes | Start independent requests together; preload what the HTML can name |
| Long task at start | Parsing and running one large chunk; start-up work for features not yet used | Split; defer the initialisation to first use |
