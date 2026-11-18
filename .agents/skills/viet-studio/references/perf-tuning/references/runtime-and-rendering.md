# Runtime and rendering: interactions, frames and memory

Read this at steps 3 and 4 of the workflow when an interaction lags, frames drop or memory grows. React re-render causes are in `react-patterns`; the design rules for UI animation (which properties, durations, reduced motion) are in `motion-craft`. This file covers finding and removing the cost in any stack, with a full section for canvas and WebGL scenes.

## Contents

1. Main-thread work and long tasks
2. Layout thrash and DOM cost
3. Workers
4. Canvas, WebGL and three.js-style scenes
   - 4.1 Measure frames
   - 4.2 CPU-bound or GPU-bound
   - 4.3 Renderer statistics
   - 4.4 Pixel ratio and resolution
   - 4.5 Draw calls: instancing and merging
   - 4.6 Textures and their GPU memory
   - 4.7 Geometry, level of detail and culling
   - 4.8 The frame loop
   - 4.9 Pause when hidden or idle
   - 4.10 Post-processing
   - 4.11 Disposing resources
5. Memory and leak hunting
6. Usual causes

## 1. Main-thread work and long tasks

One thread runs your JavaScript, style, layout and paint. While a task runs, input waits. A task over 50 ms is a long task; an interaction feels slow once input delay, handlers and the following paint add up to more than about 200 ms.

Record the slow action in the browser's Performance panel with CPU throttling at 4x (6x for low-end phones), since a development machine hides most problems. Read it in this order:

1. The interaction track, or `slowestInteraction` from the probe in `references/web-loading.md`: is the time in `inputDelay` (something else was running when the input arrived), in `handlers` (your code), or after them (style, layout, paint of what the handler changed)?
2. The long tasks under the interaction. Open the bottom-up view and sort by self time. The top few functions are the cost. Total time of a parent tells you where to look, self time tells you what to change.
3. Purple blocks (style and layout) inside or after the task, covered in section 2.

A saved profile can be read the same way: send `Profiler.start` and `Profiler.stop` over a CDP session and write the result to a `.cpuprofile` file, or run Node code with `node --cpu-prof`, then load the file in the Performance panel or summarise it with the self-time script in guide.md step 3.

Fixes, in the order from step 4 of the workflow:

- Do not do it: the handler recomputes something that did not change, filters a list that is not visible, formats values nobody reads until a panel opens.
- Do it less often: debounce work driven by typing or resize, update text readouts a few times a second and not every frame, compute once per batch and not once per item.
- Do it later: respond to the input first (show the pressed state, the spinner, the first ten rows), then do the rest after a yield. The loop that yields to the main thread every few dozen items is in the `review-deep` performance checklist.
- Do it elsewhere: a worker (section 3) or the server.
- Do it faster: a `Map` lookup in place of `array.find` inside a loop, one pass in place of chained `filter().map().filter()` over a large array, a typed array in place of an array of objects for numeric data.

Check for work repeated per item with a count, since profilers show time and not multiplicity:

```js
let calls = 0; const original = layoutRow;
layoutRow = (...a) => { calls++; return original(...a); };   // then do the action once and print calls
```

A function called 4,000 times for 40 visible rows is the finding, whatever each call costs.

## 2. Layout thrash and DOM cost

Reading geometry after writing style forces the browser to lay out immediately. In a loop this is one layout per iteration.

```js
// thrash: write, read, write, read ...
for (const el of rows) { el.style.height = h + 'px'; total += el.offsetHeight; }

// batched: all reads, then all writes
const heights = rows.map((el) => el.offsetHeight);
rows.forEach((el, i) => { el.style.height = heights[i] + pad + 'px'; });
```

Reads that force layout include `offsetWidth` and its siblings, `clientWidth`, `scrollTop`, `getBoundingClientRect()`, `getComputedStyle()` and `innerText`. In the Performance panel a forced layout shows as a layout block inside a script block, with a warning naming the line.

Count layouts for one action without the panel, over a CDP session:

```js
await cdp.send('Performance.enable');
const read = async () => Object.fromEntries((await cdp.send('Performance.getMetrics')).metrics.map((m) => [m.name, m.value]));
const before = await read();  /* do the action */  const after = await read();
console.log('layouts', after.LayoutCount - before.LayoutCount, 'style recalcs', after.RecalcStyleCount - before.RecalcStyleCount,
            'script s', (after.ScriptDuration - before.ScriptDuration).toFixed(3), 'layout s', (after.LayoutDuration - before.LayoutDuration).toFixed(3));
```

`Performance.getMetrics` also returns `Nodes`, `JSEventListeners`, `JSHeapUsedSize` and `TaskDuration` (verified in headless Chromium). One layout for one action is normal; dozens is a loop.

Other DOM costs, by how often they turn up:

- Too many nodes. Thousands of rows cost style and layout on every change. Render the visible window only (virtualisation), or give off-screen sections `content-visibility: auto` with `contain-intrinsic-size`.
- HTML labels positioned over a canvas every frame. Each write is style work on the main thread, next to the render. Position with `transform` only, skip the write when the value did not change, update on camera movement and not on every frame, and hide labels by toggling one class on a parent.
- Animating properties that need layout (`top`, `width`, `margin`). Animate `transform` and `opacity`; see `motion-craft`.
- Scroll and pointer handlers doing layout work on every event. Mark them passive, store the latest value, and do the work once in the next animation frame.

## 3. Workers

Move work off the main thread when it is CPU-bound, takes more than a frame or two, and its inputs and outputs are data: parsing and decompressing files, generating geometry, physics or orbit steps, search indexes, image decoding (`createImageBitmap` already decodes off-thread).

- Posting a message copies its payload. For large buffers pass them in the transfer list (`worker.postMessage(msg, [buffer])`), which moves ownership without a copy, and measure the round trip, because copying 50 MB each frame costs more than it saves.
- Create the worker when the feature is first used. A worker script fetched and started at load is part of the initial cost.
- A canvas can be rendered from a worker with `OffscreenCanvas`. It keeps rendering smooth while the main thread is busy with UI, at the price of every input event being forwarded by message. Worth it only when a profile shows the main thread is the bottleneck.

## 4. Canvas, WebGL and three.js-style scenes

Examples use three.js names. The method is the same for any engine or raw WebGL: count pixels, draw calls and bytes, then cut the largest.

### 4.1 Measure frames

Sampler for the time between frames, as the user sees it:

```js
window.sampleFrames = (ms = 5000) => new Promise((resolve) => {
  const gaps = []; let first = 0, last = 0;
  const tick = (now) => {
    if (last) gaps.push(now - last); else first = now;
    last = now;
    if (now - first < ms) return requestAnimationFrame(tick);
    gaps.sort((a, b) => a - b);
    const q = (p) => +gaps[Math.min(gaps.length - 1, Math.floor(p * gaps.length))].toFixed(1);
    resolve({ frames: gaps.length, fps: +((1000 * gaps.length) / (now - first)).toFixed(1), median: q(0.5), p95: q(0.95), p99: q(0.99), worst: q(1), over33ms: gaps.filter((g) => g > 33.4).length });
  };
  requestAnimationFrame(tick);
});
await sampleFrames(5000);
```

Verified output on an idle test page: `{ frames: 181, fps: 60, median: 16.7, p95: 16.7, p99: 16.8, worst: 16.8, over33ms: 0 }`, and with 25 ms of work added to each frame: `{ fps: 39.4, median: 33.2, over33ms: 9 }`.

Rules for using it:

- Sample while doing the thing that stutters (orbiting, zooming, the heavy view open), with a scripted camera path so that two runs see the same content. An idle scene measures nothing.
- The gap cannot go below the display's refresh interval, so a steady 16.7 ms says "fast enough", not how much room is left. For headroom, time your own work inside the loop:

```js
const cost = [];
renderer.setAnimationLoop((now) => {
  const t = performance.now();
  update(now); renderer.render(scene, camera);
  cost.push(performance.now() - t); if (cost.length > 300) cost.shift();
});
```

- That timer sees JavaScript and the submission of draw calls. It does not see the GPU finishing the frame: a scene limited by fill rate shows 3 ms of CPU and still misses frames. GPU timer queries (`EXT_disjoint_timer_query_webgl2`) are disabled in many browsers, so treat the test in 4.2 as the GPU measurement.
- Record which GPU you measured on. Software rendering makes every frame figure worthless:

```js
const gl = document.createElement('canvas').getContext('webgl2');
const ext = gl.getExtension('WEBGL_debug_renderer_info');
console.log(ext ? gl.getParameter(ext.UNMASKED_RENDERER_WEBGL) : gl.getParameter(gl.RENDERER), 'max texture', gl.getParameter(gl.MAX_TEXTURE_SIZE));
```

A renderer string containing SwiftShader or llvmpipe is a CPU pretending to be a GPU, which is what headless browsers and most CI machines have. On that setup a scene of 2,000 separate meshes and the same scene as one instanced mesh both ran at 6 frames per second, because rasterising 4 million pixels in software dominated. Measure frames on a real device of the target class: a phone over remote debugging (`chrome://inspect` for Android, Safari's Web Inspector for iOS), or the oldest laptop with integrated graphics you can find.

### 4.2 CPU-bound or GPU-bound

Three quick tests on the real device, each a one-line change that you undo afterwards:

| Test | If frame time drops a lot | If it barely changes |
|---|---|---|
| Halve the drawing buffer (`renderer.setPixelRatio(current / 2)`, and the same on the composer) | GPU fill bound: too many pixels, expensive fragment shaders, overdraw, post-processing. Go to 4.4 and 4.10 | Not pixel bound |
| Skip your per-frame update and render a frozen scene | CPU bound in your own code. Profile it, then 4.8 | The cost is in rendering |
| Hide half the objects (`group.visible = false`) | Draw calls or vertices. Check 4.3; then 4.5 and 4.7 | Per-object cost is not the problem |

Do this before any other work on a slow scene. It takes ten minutes and decides which half of this section applies.

### 4.3 Renderer statistics

```js
renderer.info.autoReset = false;          // otherwise each render() call resets the counters
function frame() {
  renderer.info.reset();
  composer.render();                      // or renderer.render(scene, camera)
  // read once in a while, not every frame:
  // renderer.info.render.calls, .triangles, .points, .lines
  // renderer.info.memory.geometries, .textures, renderer.info.programs.length
}
```

With the default `autoReset`, a post-processing chain leaves only the last full-screen pass in the counters (1 call, 1 or 2 triangles), which reads as a perfect scene. Verified readings from a test scene: 2,000 cubes as separate meshes gave `calls: 1886, triangles: 22622`; the same cubes as one instanced mesh gave `calls: 2, triangles: 24002`.

How to read them (rules of thumb, the device decides):

| Number | Starts to hurt around | Lever |
|---|---|---|
| Draw calls per frame | A few hundred on phones, one to two thousand on laptops | 4.5 |
| Triangles per frame | About a million on phones, several million on desktops | 4.7 |
| Textures and geometries held | Whatever exceeds memory (4.6); a count that rises as views open and close is a leak (4.11) | 4.6, 4.11 |
| Programs | Each new one is a compile hitch the first time it is drawn | 4.8 |
| Drawing-buffer pixels (`renderer.domElement.width * height`) | 2 to 3 million on phones, 8 million on integrated graphics | 4.4 |

A WebGL frame debugger (the Spector.js browser extension captures one frame and lists every draw call with its state) answers "what are these 900 calls".

### 4.4 Pixel ratio and resolution

Fragment work scales with pixels, and pixels scale with the square of the pixel ratio. A 390 by 844 phone screen is 0.33 million CSS pixels: 1.3 million at ratio 2 and 3.0 million at ratio 3. A 2560 by 1440 window at ratio 2 is 14.7 million.

- Cap the ratio: `renderer.setPixelRatio(Math.min(devicePixelRatio, 2))`, or lower on phones. Past 2 the gain in sharpness is small and the cost is real.
- Better, cap total pixels, because a ratio cap does nothing for a large window:

```js
const MAX_PIXELS = 2.5e6;                                   // choose per quality tier
const css = innerWidth * innerHeight;
renderer.setPixelRatio(Math.min(devicePixelRatio, Math.sqrt(MAX_PIXELS / css)));
```

- Multisampling multiplies the colour and depth storage by the sample count, and a half-float render target is 8 bytes per pixel against 4. A 2560 by 1440 half-float target with 4 samples is about 118 MB for colour alone. Use fewer samples, or resolve antialiasing in a post pass, on anything but strong GPUs.
- Offer quality tiers and pick the default from evidence you have (device memory, a save-data preference, a short frame-time probe at start), then let the user change it.
- Adaptive resolution: when the p95 frame time over the last second is above budget, step the ratio down by 10 to 15 percent; step up again only after several seconds under budget, so it does not oscillate.

### 4.5 Draw calls: instancing and merging

Each mesh with its own material and transform is at least one draw call, and each call has a fixed CPU cost in the driver.

- Many copies of one geometry (trees, markers, debris, stars as quads): `InstancedMesh(geometry, material, count)` with a matrix per instance. Thousands of calls become one.
- Many static meshes sharing a material: merge them once with `BufferGeometryUtils.mergeGeometries` and draw the result. They can no longer move independently.
- Many materials that differ only in a colour or a texture offset: one material with a per-instance or per-vertex attribute, or a texture atlas.
- An imported model with dozens of small parts and materials is dozens of calls. Join meshes and deduplicate materials in the asset pipeline when the model is shown as one object.
- Points and lines: one `Points` or `LineSegments` object with a large buffer, not one object per item.
- Set `matrixAutoUpdate = false` on objects that never move, so their matrices are not recomputed each frame.

### 4.6 Textures and their GPU memory

File size is download cost. Memory cost is decided by pixel dimensions, because JPEG, PNG, WebP and AVIF are decoded to raw pixels before upload:

```
bytes on the GPU = width x height x 4 (RGBA8) x 4/3 (mipmaps)
1024 x 1024  ->   5.6 MB        4096 x 2048 ->  45 MB
2048 x 2048  ->  22 MB          4096 x 4096 ->  89 MB
2048 x 1024  ->  11 MB          8192 x 4096 -> 179 MB
```

An 8192 by 4096 map is 179 MB on the GPU whether the file is 250 kB or 8 MB. `scripts/bundle-report.mjs` lists the largest images by pixel count with the decoded size, so run it on the asset folder before guessing. Count how many such textures can be loaded at once in the worst view, add render targets, and compare with what the target device has. Phones start dropping the WebGL context or reloading the tab in the hundreds of megabytes.

Levers, largest first:

1. Resolution by need. A texture needs about as many texels as the screen pixels it can cover at the closest allowed view. Ship tiers (1k, 2k, 4k, 8k), load the small one first, and swap in a larger one only when the camera is close and the device can take it. Never load the largest tier on a device whose `MAX_TEXTURE_SIZE` is below it: the engine then resizes it on the main thread or fails.
2. GPU-compressed formats. KTX2 with Basis Universal is transcoded to the device's native block format (ASTC, BC7, ETC2) and stays compressed in memory: about 1 byte per pixel for the high-quality modes and half that for the small ones, against 4. That is 45 MB in place of 179 MB for the map above. three.js loads these with `KTX2Loader` (it needs the transcoder files and `detectSupport(renderer)`); encoders include `toktx`, `basisu` and the texture commands of `gltf-transform` (check `--help` for the flags in your version). Use UASTC-style modes for normal maps, since the smallest modes smear them.
3. Fewer channels and maps. A greyscale mask stored as RGBA is four times what it needs. Pack roughness, metalness and occlusion into one texture.
4. Release what the current view does not use (4.11).
5. Decode off the main thread: load through `createImageBitmap` (`ImageBitmapLoader` in three.js). A large image decoded synchronously at first use is a hitch of tens to hundreds of milliseconds.
6. Anisotropic filtering at the device maximum on every texture costs GPU time for little visible gain away from grazing angles. Set 4 to 8 where it shows (ground planes, large globes), 1 elsewhere, and measure.

### 4.7 Geometry, level of detail and culling

- Triangles should follow screen size. A model that covers 80 pixels does not need 300,000 triangles. Provide two or three levels (`LOD` with `addLevel(mesh, distance)`), or simplify in the pipeline (`gltf-transform simplify`, `gltfpack`; check their help for options).
- Frustum culling is on by default per object and works from the bounding sphere. A merged or instanced object is culled as a whole, so split very large merged sets into spatial chunks.
- Nothing culls what is hidden behind other geometry. For content inside or behind large bodies, toggle `visible` yourself from the camera position.
- Compressed geometry (Draco, meshopt) is a download win and a decode cost at load. Decode in a worker (the loaders do this when configured), and measure load time on the target device, not only bytes.
- Index and vertex buffers are memory too: 1 million vertices with position, normal and UV as floats is 32 MB. Quantise attributes in the pipeline.

### 4.8 The frame loop

Everything inside the loop runs 60 or 120 times a second. Profile ten seconds of it and read the bottom-up view.

- Allocation in the hot path. `new Vector3()`, array literals, `concat`, `map`, spread, a fresh `Map` or closure per frame all feed the garbage collector, which then pauses the loop: the trace shows a sawtooth heap and periodic GC slices. Reuse scratch objects declared outside the loop.

```js
// per frame: one Vector3 and one array per object
for (const o of objects) { const p = o.position.clone().project(camera); pts.push([p.x, p.y]); }

// reused scratch, typed array sized once
const scratch = new THREE.Vector3(), pts = new Float32Array(objects.length * 2);
for (let i = 0; i < objects.length; i++) { scratch.copy(objects[i].position).project(camera); pts[2 * i] = scratch.x; pts[2 * i + 1] = scratch.y; }
```

- Work that does not need frame rate. Text readouts, label collision, picking, far-away simulation and anything a person reads can run every 100 to 250 ms or when its inputs change. Keep per-frame only what moves on screen.
- Work for things that are not visible: updating objects of a hidden layer, particles outside the view, a second scene behind an overlay. Test visibility first, then update.
- Lookups and configuration resolved again every frame (a quality profile, a file name, `find` over a list). Resolve when the inputs change and keep the result.
- DOM reads and writes in the loop (section 2).
- Shader compilation on first sight of a material is a hitch of tens of milliseconds or more. Warm materials up during loading (three.js has `renderer.compile` and an async variant in recent versions).
- Texture uploads are synchronous at first use. Stagger them over several frames after a view opens.
- Scale motion by the time delta and clamp the delta, so speed does not depend on the display's refresh rate and a long pause does not produce one giant step.

### 4.9 Pause when hidden or idle

The browser stops `requestAnimationFrame` in a background tab. It does not stop it when the canvas is scrolled out of view, covered by another view of the app, or showing a scene in which nothing moves. A static scene rendered 60 times a second is the most common waste in WebGL apps, and it shows up as heat and battery drain, not as dropped frames.

```js
let needsRender = true;
const invalidate = () => { needsRender = true; };
controls.addEventListener('change', invalidate);          // camera moved
addEventListener('resize', invalidate);
// call invalidate() when a texture finishes loading, a layer toggles, time advances

const loop = (now) => {
  const cameraMoved = controls.update();                  // true while damping is still settling
  const animating = stepAnimations(now);                  // your own: true while something changes
  if (!needsRender && !cameraMoved && !animating) return;
  needsRender = false;
  renderer.render(scene, camera);
};
renderer.setAnimationLoop(loop);

new IntersectionObserver(([entry]) => {                   // canvas scrolled out of view: stop entirely
  renderer.setAnimationLoop(entry.isIntersecting ? loop : null);
}).observe(renderer.domElement);
```

Also stop one scene's loop when another full-screen view takes over, cap the rate on low-power tiers (render every second frame), and treat a paused simulation as idle. Guard with a counter of rendered frames over ten idle seconds: the expected value is close to zero.

### 4.10 Post-processing

Every pass is at least one full-screen draw, and bloom is a chain of them over several mip levels. Cost scales with pixels, so the levers are those of 4.4 plus:

- Count the passes and remove any whose effect is not visible in a side-by-side screenshot.
- Run expensive passes at half resolution and upsample; blur hides it.
- Keep render targets at 8 bits per channel unless the effect needs high dynamic range.
- Disable passes that are off for the current view by removing them from the chain. A pass with zero strength still costs a full-screen draw.

### 4.11 Disposing resources

The garbage collector frees JavaScript objects, not GPU memory. Geometries, materials, textures and render targets live until `dispose()` is called on each.

```js
function disposeTree(root) {
  root.traverse((o) => {
    o.geometry?.dispose();
    for (const m of [].concat(o.material ?? [])) {
      for (const value of Object.values(m)) if (value?.isTexture) value.dispose();
      m.dispose();
    }
  });
  root.removeFromParent();
}
```

- Shared resources must not be disposed while another object uses them. Keep a reference count or a cache that owns them. A disposed texture or geometry that is still on a rendered object is silently uploaded again on the next frame (seen in testing: the texture count stayed at 1 after `dispose()` until the mesh was removed).
- Close `ImageBitmap`s (`bitmap.close()`) after upload and drop references to decoded image data.
- Test for leaks with the counters: open and close the heavy view ten times and compare `renderer.info.memory` before and after. Both numbers should return to where they started. Expose them on a debug hook so an automated test can assert it.

## 5. Memory and leak hunting

A leak is memory that grows with a repeated action and does not come back after garbage collection. Growth during loading that then stays flat is a footprint; treat that as a size problem (what is held, and does it need to be).

Step 1, prove it and get the rate. Repeat one reversible action (open and close a dialog, navigate away and back, add and remove an item), force a collection, read the heap. Over a CDP session:

```js
await cdp.send('Performance.enable'); await cdp.send('HeapProfiler.enable');
const read = async () => {
  await cdp.send('HeapProfiler.collectGarbage');
  const heap = await cdp.send('Runtime.getHeapUsage');
  const m = Object.fromEntries((await cdp.send('Performance.getMetrics')).metrics.map((x) => [x.name, x.value]));
  return { usedMB: +(heap.usedSize / 1e6).toFixed(2), nodes: m.Nodes, listeners: m.JSEventListeners };
};
const series = [await read()];
for (let round = 0; round < 4; round++) { for (let i = 0; i < 10; i++) await doAndUndo(page); series.push(await read()); }
console.log(series);
```

Verified on a test page. A clean open and close: `1.21, 1.29, 1.29, 1.29, 1.30` MB with nodes steady at 43. A leaking handler: `1.3, 5.3, 9.3, 13.3, 17.3` MB with nodes `43, 40054, 80064, 120074, 160084`, a steady 0.4 MB and 4,000 nodes per action. The first round often grows (caches fill, code compiles); judge from round two on. `performance.memory` in the page gives a rougher number, Chromium only.

A rising `nodes` count with a flat document means detached DOM: elements removed from the page and still referenced from JavaScript. A rising `listeners` count means handlers added on each open and never removed.

Step 2, find what is retained. In the Memory panel: do the action once to warm up, take a heap snapshot, do the action ten times, take another, and open the second in Comparison view sorted by size delta. Constructors with a positive delta that is a multiple of ten are the candidates. Type "Detached" in the class filter for detached DOM trees. Select an object and read the Retainers pane from the bottom up: the chain ends at the variable, listener, timer or cache that keeps it alive. From a script, `HeapProfiler.takeHeapSnapshot` streams the same file as `HeapProfiler.addHeapSnapshotChunk` events; write the chunks to a `.heapsnapshot` file and load it in the panel.

Step 3, fix the retainer, then rerun step 1 to see a flat series.

The usual retainers:

| Retainer | Looks like | Fix |
|---|---|---|
| Listener on `window`, `document` or a long-lived object | Added in a setup function with no matching removal | Remove on teardown, or pass an `AbortSignal` and abort it |
| Timer or animation loop | `setInterval` or a frame callback started per open, never cleared | Clear on close; one loop for the app |
| Unbounded cache or history | A `Map` keyed by id or URL that only grows; an undo stack; a log array | A size limit with eviction; `WeakMap` when the key is an object |
| Closure capturing a large object | A callback that keeps a whole response or scene alive for one field | Copy out the field |
| Observers and subscriptions | `ResizeObserver`, `IntersectionObserver`, store subscriptions, sockets | Disconnect and unsubscribe on teardown |
| Detached DOM | A removed element kept in an array or a module variable | Drop the reference |
| GPU resources | Textures and geometries of closed views | 4.11 |
| Object URLs and bitmaps | `URL.createObjectURL` without `revokeObjectURL`, unclosed `ImageBitmap` | Revoke and close |

In Node the method is the same with different tools: `process.memoryUsage()` logged over time for the rate (watch `heapUsed`, and `external` or `arrayBuffers` for buffers), `node --inspect` with the Memory panel for snapshots, `--heapsnapshot-signal=SIGUSR2` to write a snapshot from a running process, and `--heap-prof` for an allocation profile of a script.

## 6. Usual causes

| Symptom | Usual cause | Fix |
|---|---|---|
| Click responds late | A long synchronous handler, or a long task already running when the input arrives | Paint feedback first, then yield; split or move the work |
| Typing lags | Work on every keystroke proportional to the data (filter, validate, render a long list) | Debounce, virtualise, precompute an index |
| Scroll stutters | Layout in scroll handlers, non-passive listeners, huge DOM | Batch reads and writes, passive listeners, render the visible window |
| Low frame rate that follows window size | Fill bound: pixel ratio, multisampling, post-processing | 4.4, 4.10 |
| Low frame rate that follows object count | Draw calls or vertices | 4.5, 4.7 |
| Smooth, with a hitch every few seconds | Garbage collection from per-frame allocation | 4.8 |
| Hitch the first time something appears | Shader compile, texture decode and upload | Warm up while loading, decode off-thread, stagger uploads |
| Fans spin on a still scene | The loop renders when nothing changes | 4.9 |
| Tab reloads or context lost on phones | Texture memory: too many large uncompressed maps | 4.6 |
| Memory climbs with every open and close | Listeners, timers, caches, undisposed GPU resources | Sections 5 and 4.11 |
