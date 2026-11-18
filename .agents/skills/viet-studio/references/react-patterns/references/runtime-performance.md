# Runtime performance: re-renders, rendering, hot-path JavaScript

Rules for tiers 5 to 7 plus effect and ref patterns. Profile first: most components do not need any of this, and the ones that do are obvious in the React profiler.

If React Compiler is enabled, it memoizes components, values and callbacks and hoists static JSX automatically. Do not add `memo`, `useMemo` or `useCallback` by hand in that case. Rules about correctness (derived state, updater functions, stable references in lists, where state lives) still apply.

## Re-renders

### Derive during render

If a value can be computed from current props and state, compute it. Do not store it, and do not set state in an effect in response to a prop change; to reset state when an identity changes, give the component a `key`.

```tsx
// Wrong: a second render and a value that can drift
const [fullName, setFullName] = useState('')
useEffect(() => { setFullName(first + ' ' + last) }, [first, last])

// Right
const fullName = first + ' ' + last
```

### State for user intent, fallback for defaults

```tsx
// Wrong: copies the prop once and never follows it
const [theme, setTheme] = useState(serverTheme)

// Right: undefined means "the user has not chosen"
const [chosen, setChosen] = useState<Theme | undefined>(undefined)
const theme = chosen ?? serverTheme
```

### Components at module level

```tsx
// Wrong: Row is a new component type each render and is remounted
function List({ items, dense }) {
  const Row = ({ item }) => <li className={dense ? 'dense' : ''}>{item.name}</li>
  return <ul>{items.map((item) => <Row key={item.id} item={item} />)}</ul>
}

// Right
function Row({ item, dense }: { item: Item; dense: boolean }) {
  return <li className={dense ? 'dense' : ''}>{item.name}</li>
}
```

Symptoms of the wrong form: inputs lose focus on every keystroke, animations restart, effects clean up and rerun on each parent render, scroll position resets.

### Updater functions

Use `setState((curr) => next)` whenever the next value depends on the current one: inside callbacks, effects, timers and async code. It removes the state from the dependency list, keeps the callback's identity stable and cannot read a stale value. Returning the same reference from the updater skips the render. A direct set is fine for a constant or a value taken from the event.

### Lazy initial state

```tsx
// Wrong: parses storage on every render
const [settings, setSettings] = useState(JSON.parse(localStorage.getItem('settings') || '{}'))

// Right: once
const [settings, setSettings] = useState(() => {
  const stored = localStorage.getItem('settings')
  return stored ? JSON.parse(stored) : {}
})
```

For reading storage, building an index or map, or any heavy transformation. Not needed for primitives or cheap literals.

### Interaction logic in handlers

```tsx
// Wrong: the action is modeled as state, and reruns when theme changes
useEffect(() => {
  if (submitted) { post('/api/register'); showToast('Registered', theme) }
}, [submitted, theme])

// Right
function handleSubmit() {
  post('/api/register')
  showToast('Registered', theme)
}
```

### Subscribe to what you render

- Read dynamic values at the point of use. A button that only needs a search param inside its click handler should read `window.location.search` there, not subscribe with a hook and re-render on every URL change.
- Subscribe to the derived boolean, not the continuous value: a media query hook that changes twice instead of a window width that changes on every pixel.
- In a store, select the smallest slice (`useStore((s) => s.items.length > 0)`), not the whole object.

### Transitions and deferred values

```tsx
function Search({ items }: { items: Item[] }) {
  const [query, setQuery] = useState('')
  const deferredQuery = useDeferredValue(query)
  const filtered = useMemo(
    () => items.filter((item) => fuzzyMatch(item, deferredQuery)),
    [items, deferredQuery],
  )
  const isStale = query !== deferredQuery
  return (
    <>
      <input value={query} onChange={(e) => setQuery(e.target.value)} />
      <div style={{ opacity: isStale ? 0.7 : 1 }}><ResultsList results={filtered} /></div>
    </>
  )
}
```

- `useDeferredValue` for a heavy render driven by input. The expensive computation must be memoized on the deferred value, or it still runs every render.
- `startTransition` for frequent non-urgent updates.
- `useTransition` in place of a manual `isLoading` flag: `isPending` resets even when the action throws, and a newer transition supersedes a pending one.

### Refs for transient values

Values that change many times per second and are not themselves rendered (pointer position, scroll offset, interval handles, drag state) go in `useRef`. Update the DOM node directly through a ref and `transform`. Storing them in state renders the component on every event.

### Memoization that works

Only when a profile shows a problem and the compiler is off:

- Extract the expensive part into a `memo` component so the parent's early return (`if (loading) return <Skeleton />`) skips it entirely.
- A default value that is an object, array or function defeats `memo`, because it is recreated on each render. Hoist it: `const NOOP = () => {}` then `onClick = NOOP`.
- Do not wrap a cheap expression with a primitive result in `useMemo`; the hook costs more than the expression.
- Split a memo or effect that does two unrelated things with different dependencies into two, so changing the sort order does not redo the filtering.
- Depend on primitives (`user.id`), or on a derived boolean (`width < 768`) rather than the raw value, so the effect runs on the transition and not on every change.

## Rendering

### Conditional rendering with numbers

`{count && <Badge />}` renders `0`. Use a ternary or an explicit comparison whenever the left side can be `0`, `NaN` or an empty string. In React Native this is a crash, not a stray character.

### Long lists

```css
.message-item {
  content-visibility: auto;
  contain-intrinsic-size: 0 80px;
}
```

The browser skips layout and paint for off-screen rows; with a thousand rows, initial render is roughly an order of magnitude cheaper. The intrinsic size keeps the scrollbar stable. For several thousand rows, or rows with heavy components, virtualize.

### Hydration without flicker

A value that exists only in the browser (theme, saved preference) has three wrong implementations: reading storage during render breaks on the server; reading it in an effect flashes the default; suppressing the warning hides the bug. Set it with an inline script that runs before paint:

```tsx
<div id="theme-root">{children}</div>
<script
  dangerouslySetInnerHTML={{
    __html: `(function(){try{var t=localStorage.getItem('theme')||'light';
      document.getElementById('theme-root').className=t}catch(e){}})();`,
  }}
/>
```

Use `suppressHydrationWarning` only on a single element whose text is expected to differ (a locale-formatted timestamp, a random ID), never to silence a real mismatch.

### Keep state while hidden

```tsx
<Activity mode={isOpen ? 'visible' : 'hidden'}>
  <ExpensiveMenu />
</Activity>
```

For tabs, drawers and panels that are toggled often and are costly to rebuild. Hidden content keeps its state and DOM and its effects are cleaned up.

### Smaller items

- Animate a wrapper `div` around an SVG, not the `svg` element; many browsers do not hardware-accelerate transforms on SVG elements.
- Reduce SVG coordinate precision (one decimal is usually enough at icon sizes) with an optimizer.
- Static JSX that never changes can be hoisted to a module constant; this matters mainly for large inline SVG.
- Do not interleave DOM writes and layout reads. Reading `offsetWidth` or `getBoundingClientRect()` between style changes forces a synchronous reflow each time. Batch reads, then writes, or change a class.

## Effects and refs

### Initialize once per app, not per mount

```tsx
// Wrong: runs twice in development and again on any remount
useEffect(() => { loadFromStorage(); checkAuthToken() }, [])

// Right
let didInit = false
function App() {
  useEffect(() => {
    if (didInit) return
    didInit = true
    loadFromStorage()
    checkAuthToken()
  }, [])
}
```

### Stable subscriptions with changing handlers

An effect that subscribes with a callback prop resubscribes whenever the callback's identity changes. Keep the subscription stable and call the latest handler:

```tsx
// React 19.2 and later
const onEvent = useEffectEvent(handler)
useEffect(() => {
  window.addEventListener(event, onEvent)
  return () => window.removeEventListener(event, onEvent)
}, [event])
```

On older versions, store the handler in a ref updated in an effect and call `ref.current` from a stable listener. Never put an effect event in a dependency array: its identity changes on purpose, and listing it makes the effect run every render.

## Hot-path JavaScript

Apply only inside loops and handlers that a profile shows are hot.

| Instead of | Use | Why |
|---|---|---|
| `array.find` inside a loop | Build a `Map` by key once | 1000 x 1000 lookups become 2000 operations |
| `array.includes` for repeated membership tests | A `Set` | Constant-time lookup |
| `.filter().map()` chains over large arrays | One loop, or `flatMap` returning `[]` to drop | One pass, no intermediate array |
| Sorting to find the minimum or maximum | One loop | Linear instead of n log n |
| `Math.max(...bigArray)` | A loop | Spread fails past roughly a hundred thousand elements |
| `.sort()` on props or state | `.toSorted()`, `.toReversed()`, `.with()` | The mutating forms corrupt React state |
| Comparing arrays by sorting or serializing | Compare lengths first, then elements | Different lengths can never be equal |
| `new RegExp` or `new Intl.NumberFormat` in render | Hoist to module scope, or memoize when the locale varies | Construction is expensive; Intl objects especially |
| Repeated `localStorage` or cookie reads | A module-level cache, invalidated on `storage` and `visibilitychange` | Synchronous I/O |
| Repeating a pure computation with the same inputs | A module-level `Map` cache | Works in handlers and utilities, not only components |
| Non-urgent work in a handler (analytics, persistence) | `requestIdleCallback` with a timeout and a `setTimeout` fallback | Keeps the main thread free for input |

A regular expression with the global flag keeps `lastIndex` between calls; a hoisted global regex used with `.test()` alternates results. Hoist without the flag or reset the index.

## Checklist

- [ ] No state that is derivable, and no effect that only copies props or state
- [ ] No component defined inside another
- [ ] State updates that depend on current state use the updater form
- [ ] Expensive initial state uses a function
- [ ] Action side effects run in handlers
- [ ] Per-frame values live in refs
- [ ] Heavy input-driven renders use a deferred value with memoization
- [ ] Numeric conditions use a ternary
- [ ] Long lists use `content-visibility` or virtualization
- [ ] Client-only values do not flash on load
- [ ] Manual memoization exists only where a profile justified it
