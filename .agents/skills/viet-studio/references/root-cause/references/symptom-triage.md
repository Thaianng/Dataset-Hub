# Symptom triage

Decision trees for the common kinds of failure. Each one ends in a place to look or an experiment to run; none of them replaces proving the cause (workflow step 5).

## Cannot reproduce

Work out which kind of dependence hides the failure, then make that condition worse on purpose until it fails every time.

| Suspect | Signs | Make it fail reliably |
|---|---|---|
| Timing | Fails under load, on slow machines, or only in CI | Add timestamps around the suspect code; insert an artificial delay to widen the race window; run it concurrently or in a tight loop |
| Environment | Fails on one machine, one browser, one OS | Compare runtime versions, environment variables, locale, time zone, installed dependency versions; run it in a clean checkout or in CI |
| State | Fails only after something else ran, or only with real data | Run the scenario alone, then after the suspected predecessor; look for globals, singletons, caches, leftover files or rows; compare an empty data store against a populated one |
| Order | A test fails in the suite and passes alone | Run the suite in random order or run only the failing test plus the one before it; the pair that fails together shares state |

If it still appears random after those, do not ship a speculative fix. Add narrow logging at the suspect location, note the exact conditions seen so far, and wait for the next occurrence with better evidence. Say in the report that the cause is not proven.

## A test fails after a change

1. Did the change touch code the test covers?
   - Yes: decide which one is wrong. If the behavior change was intended, update the test and say why. If not, the code has a bug.
   - No: suspect a side effect. Check shared state, module-level initialization, changed imports, global configuration, test order.
2. Was the test already intermittent before the change? Check its history in CI. If so, treat it as a flaky test: timing, order dependence or an external dependency (see `test-first`).
3. Does it fail alone? If it passes alone and fails in the suite, another test is polluting it; bisect the list of tests that run before it.

Do not mark the test as skipped to move on. A skipped test is an unresolved bug with the alarm disconnected.

## The build fails

| Error kind | Check |
|---|---|
| Type error | Read the full message and the types at the cited location; the first type error is usually the real one, the rest cascade |
| Import or module not found | The file exists, the export name matches, the path and its letter case are right, the package is in the manifest |
| Config error | Syntax and schema of the build config; a config key renamed by a tool upgrade |
| Dependency error | Manifest and lockfile agree; reinstall from the lockfile; check for two versions of the same package |
| Environment error | Runtime version, OS, missing environment variable, missing native toolchain |

"Works locally, fails in CI" is almost always one of: an untracked or ignored file that exists locally, a dependency installed globally on your machine, a case-insensitive file system hiding a wrong path, or a different runtime version.

## Runtime error

| Symptom | Where to look |
|---|---|
| "Cannot read properties of undefined" and relatives | Something is absent that the code assumes present. Trace the value backward: where is it created, and which path leaves it unset? Bisect the data flow |
| Network or CORS error | The request URL, method, headers and the server's allowed origins. A CORS error in the browser often masks a 500 that carried no CORS headers; check the server log |
| Blank page or render error | Console first, then the error boundary, then whether the root element and the bundle loaded at all |
| Wrong result, no error | Log the value at each boundary of the pipeline and find the first point where it departs from the expected one |
| Works once, fails on repeat | Leftover state: caches, listeners not removed, non-idempotent initialization |
| Memory grows over time | Listeners, timers and references never released; an unbounded cache |

## Network status

| Status | Meaning for the hunt |
|---|---|
| 4xx | The client sent the wrong URL, payload or credentials. Inspect the request before the server code |
| 401 or 403 | Authentication versus authorization; check which one the server actually evaluated |
| 5xx | The server failed. The response body rarely has the reason; the server log does |
| Timeout | Server processing time, payload size, or a dependency the server waits on |
| No request at all | The code path that should send it did not run, or it was blocked client-side. Look at the caller, not the endpoint |
| Duplicate requests | A handler bound twice, an effect running twice, or a retry without deduplication |

For each request compare five things against what the code intends: URL, method, headers, payload, response body. Timing comes after those.

## Browser and UI bugs

Work from the live page, not from the source. What the code suggests and what the browser renders differ often enough to matter.

1. **Reproduce** on the page and take a screenshot of the wrong state.
2. **Inspect** in this order: console errors and warnings, the DOM node in question, its computed styles, the network requests behind its data.
3. **Classify** the fault as markup, style, script or data. Compare the actual DOM with the expected structure, the computed style with the intended one, and the data that reached the component with the data the API returned.
4. **Fix** in source, reload, take a second screenshot and compare it with the first. Confirm the console is clean.

Details that save time:

- After changing the viewport or the font, measure layout only once fonts have loaded and resize handlers have settled, or you measure a transient.
- Read console output by level. Errors: uncaught exceptions, failed requests, framework errors, security policy violations. Warnings: deprecations and framework hints that often point at the bug. A page meant for production should produce neither.
- For interaction bugs, write the expected state after each step before running it, including what the console and the network should show, then try the hostile variants: rapid repeated clicks, undo straight after do, navigating away mid-request.
- A style that "does not apply" is usually overridden. The computed-styles view shows which rule won and why.
- For visual polish and accessibility issues beyond the bug at hand, use `ui-audit`.

## It is slow

Treat slowness as a bug with a number attached. Measure before changing anything, change one thing, measure again the same way, and revert a change that does not move the number beyond run-to-run noise.

| What is slow | Measure first |
|---|---|
| First page load | Time to first byte, then bundle size, then render-blocking resources in the network waterfall |
| An interaction | Main-thread long tasks (over 50 ms) in a performance trace |
| One endpoint | Its database queries and their plans |
| Every endpoint at once | Connection pool waits, memory, CPU; time spent waiting for a connection rather than executing points at the pool |
| Intermittently | Lock contention, garbage collection pauses, an external dependency |

The fuller performance checklist lives in `review-deep`; React rendering problems go to `react-patterns`.
