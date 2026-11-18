# React patterns

Good React code fetches in parallel, ships little JavaScript, keeps state in the smallest place that works, and builds variation by composing parts instead of adding flags. The usual failure is effort in the wrong order: `useMemo` sprinkled over components while three sequential awaits add a second to every page, and a component that grows a new boolean prop for each new screen.

## Workflow

1. **Find out what the project runs.** React version, framework and router, whether React Compiler is enabled (if it is, manual `memo`, `useMemo` and `useCallback` are mostly unnecessary and should not be added), and which data library is already in use. Use what is there.
2. **Measure before changing anything** when the task is performance: the network panel for request order, the bundle analyzer for size, the React profiler for commit count and duration. Write the numbers down.
3. **Fix in priority order.** Work down the table below and stop when the problem is solved. A lower tier never compensates for a higher one.
4. **Shape components by composition** when adding a variant or a new screen (see below).
5. **Verify with the same measurement** and report before and after: requests now overlapping, kilobytes removed from the initial bundle, commits per interaction. For behavior, run the project's own type check, lint and tests; do not install tooling just to verify. If nothing could be measured or run, say so in the first lines of the reply.
6. **Name what you saw outside the task.** While reading, check every file you open against the red flags below. One that the task does not cover (a server action with no session check on a performance job, a clickable `div` next to the code you changed) goes in the reply as "noticed, not changed" with file and line. Do not fix it silently and do not leave it unsaid; a security flag is reported even when the request was about something else.

## Priority order

| Tier | Area | Impact | Typical gain |
|---|---|---|---|
| 1 | Request waterfalls | Critical | Each removed sequential await saves a full round trip |
| 2 | Bundle size | Critical | Hundreds of kilobytes and hundreds of milliseconds of startup |
| 3 | Server rendering and data | High | Smaller payloads, no duplicate queries, no leaked data |
| 4 | Client data fetching | Medium to high | Fewer duplicate requests and listeners |
| 5 | Re-renders | Medium | Responsive input, fewer wasted commits |
| 6 | Rendering and hydration | Medium | Less browser work, no flicker |
| 7 | JavaScript micro-performance | Low to medium | Only in measured hot paths |

## Tier 1: remove waterfalls

**Run independent work together.**

```ts
// Wrong: three round trips
const user = await fetchUser()
const posts = await fetchPosts()
const comments = await fetchComments()

// Right: one
const [user, posts, comments] = await Promise.all([fetchUser(), fetchPosts(), fetchComments()])
```

**Start early, await late.** When one call depends on another, start everything that can start and chain only the dependent part.

```ts
// Wrong: config waits for auth for no reason
const session = await auth()
const config = await fetchConfig()
const data = await fetchData(session.user.id)

// Right
const sessionPromise = auth()
const configPromise = fetchConfig()
const session = await sessionPromise
const [config, data] = await Promise.all([configPromise, fetchData(session.user.id)])
```

**Await inside the branch that needs the value.** An early return should not pay for a fetch it never uses, and a cheap synchronous check goes before an awaited flag.

**Do not block the page on one section's data.** Move the fetch into the component that needs it and wrap that component in `<Suspense>`, so the shell renders at once.

```tsx
// Wrong: header, sidebar and footer all wait
async function Page() {
  const data = await fetchData()
  return <Layout><DataTable data={data} /></Layout>
}

// Right: only the table waits
function Page() {
  return <Layout><Suspense fallback={<TableSkeleton />}><DataTable /></Suspense></Layout>
}
async function DataTable() {
  const data = await fetchData()
  return <table>{/* rows */}</table>
}
```

Skip the boundary when the data decides the layout, when it is above-the-fold content that search engines must see, or when the query is so fast that a skeleton only adds a flash.

**Server components fetch in parallel only as siblings.** A parent that awaits before rendering a child makes the child wait. Give each async section its own component and let a synchronous parent render them side by side.

## Tier 2: ship less JavaScript

**Import from the module, not the barrel.** A package entry file that re-exports thousands of modules can cost 200 to 800 ms just to import, and tree shaking does not help when the library is external.

```tsx
// Wrong: loads the whole library's module graph
import { Button, TextField } from '@mui/material'

// Right
import Button from '@mui/material/Button'
import TextField from '@mui/material/TextField'
```

In Next.js, keep the normal import and list the package in `optimizePackageImports`; that keeps types and autocomplete. Check that a library ships types for its deep paths before using them.

**Load heavy components on demand.**

```tsx
// Wrong: a 300 KB editor in the main chunk
import { CodeEditor } from './code-editor'

// Right
const CodeEditor = dynamic(() => import('./code-editor').then((m) => m.CodeEditor), { ssr: false })
```

Outside Next.js use `React.lazy` with `<Suspense>`. Then preload on intent (`onMouseEnter` and `onFocus` calling `void import('./code-editor')`) so the click does not wait.

**Defer what the user does not interact with:** analytics, error tracking, chat widgets load after hydration. **Keep dynamic paths statically analyzable:** `import(map[name])` with string values forces the bundler to include everything it might mean; a map of `() => import('./x')` functions does not.

## Tier 3: server side

**Server actions are public endpoints.** Validate input, authenticate and authorize inside every action; a layout or middleware guard does not cover a direct call.

```ts
'use server'
// Wrong
export async function deleteUser(id: string) { await db.user.delete({ where: { id } }) }

// Right
export async function deleteUser(id: string) {
  const session = await verifySession()
  if (!session || (session.user.role !== 'admin' && session.user.id !== id)) throw new Error('Unauthorized')
  await db.user.delete({ where: { id } })
}
```

**Pass only what the client component uses.** Everything crossing the server to client boundary is serialized into the HTML. `<Profile name={user.name} />` instead of `<Profile user={user} />` when the user object has fifty fields.

**Never keep request data in module scope on the server.** Module variables are shared by concurrent requests, so one user's data shows up in another's response. Pass it through props or use `React.cache()`, which also deduplicates a query (auth, database) within one request. Call cached functions with primitives; an inline object argument never hits the cache.

**Do post-response work after the response.** Logging, analytics and cache invalidation go in Next's `after()` instead of an `await` before `return`.

## Tier 4: client data

- Fetch through a caching library already in the project (SWR or TanStack Query) instead of `useEffect` plus `useState`, so ten components asking for the same key make one request.
- Add `{ passive: true }` to `touchstart`, `touchmove` and `wheel` listeners that never call `preventDefault()`; otherwise scrolling waits on them.
- Version `localStorage` keys (`prefs:v2`), store only the fields the UI needs, and wrap every read and write in `try/catch`, because storage throws in private mode and when full.

## Tier 5: re-renders

**Derive, do not sync.** If a value can be computed from props and state, compute it during render. State plus an effect that copies it costs an extra render and drifts.

```tsx
// Wrong
const [fullName, setFullName] = useState('')
useEffect(() => { setFullName(first + ' ' + last) }, [first, last])

// Right
const fullName = first + ' ' + last
```

**Never define a component inside a component.** It is a new type on every render, so React remounts it: inputs lose focus on each keystroke, effects rerun, scroll resets. Define it at module level and pass props.

**Use the updater form when the next state depends on the current one.**

```tsx
// Wrong: stale closure, and the callback changes whenever items changes
const add = useCallback((item) => setItems([...items, item]), [items])

// Right
const add = useCallback((item) => setItems((curr) => [...curr, item]), [])
```

**Do an action's side effects in its event handler,** not in an effect watching a flag the handler set.

**Keep input urgent and heavy results deferred.** `useDeferredValue(query)` feeding a memoized filter keeps typing responsive; `startTransition` marks non-urgent updates; `useTransition` replaces a hand-rolled `isLoading` flag.

**Values that change every frame do not belong in state.** Pointer position, scroll offset and timers go in a ref and write to the DOM directly.

Also: pass a function to `useState` for expensive initial values; subscribe to the derived boolean (`useMediaQuery('(max-width: 767px)')`) instead of the raw width; depend on `user.id`, not `user`; do not wrap a cheap primitive expression in `useMemo`.

## Tier 6: rendering

```tsx
// Wrong: renders "0" when count is 0
{count && <Badge>{count}</Badge>}

// Right
{count > 0 ? <Badge>{count}</Badge> : null}
```

- Long lists: `content-visibility: auto` with `contain-intrinsic-size` on each row lets the browser skip off-screen layout and paint; virtualize once the list reaches the thousands.
- Client-only values (theme, saved preferences) rendered on the server: set them with a small inline script before hydration instead of an effect, which flashes the default first.
- Panels toggled often with expensive contents: `<Activity mode={open ? 'visible' : 'hidden'}>` keeps state and DOM instead of remounting.
- `.sort()` mutates props and state; use `.toSorted()`.

The long tail for tiers 3 to 7 is in the reference files listed below.

## Composition over configuration

Each boolean prop doubles the states a component can be in, and most combinations are never tested. When a second or third flag appears, stop and split.

```tsx
// Wrong: one component, eight possible modes
<Composer isThread isEditing={false} showAttachments channelId="abc" />

// Right: explicit variants built from shared parts
function ThreadComposer({ channelId }: { channelId: string }) {
  return (
    <Composer.Provider channelId={channelId}>
      <Composer.Frame>
        <Composer.Input />
        <AlsoSendToChannel />
        <Composer.Footer><Composer.Formatting /><Composer.Submit /></Composer.Footer>
      </Composer.Frame>
    </Composer.Provider>
  )
}
```

- **Compound components:** parts share state through context, and each consumer composes the parts it needs. No `renderHeader`, no `showFooter`.
- **A context interface of `{ state, actions, meta }`:** parts depend on the interface, and each provider decides where state lives (local, a store, synced from a server). Swap the provider, keep the UI.
- **Lift state into the provider,** so a button outside the visual frame can still call `actions.submit`. Do not sync state upward with an effect or read it out of a ref.
- **Prefer `children` to `renderX` props.** Keep a render prop only when the parent must hand data to the child, as in a list's `renderItem`.
- **React 19:** `ref` is an ordinary prop (no `forwardRef`), and `use(Context)` replaces `useContext` and may be called conditionally.

Read `references/composition-and-state.md` before designing a reusable component or restructuring one with more than two mode flags.

## Where state lives

| State | Home |
|---|---|
| One component's UI state | `useState` |
| Shared by two or three siblings | Lifted to their parent |
| Filters, pagination, anything worth sharing in a link | URL search params |
| Remote data | The server-state cache (SWR, TanStack Query), not a copy in `useState` |
| Read often, written rarely (theme, locale, session) | Context |
| Complex client state used across the app | A store with selectors |

State holds the minimal ground truth: what the user chose and what is happening (`isOpen`, `pressed`, `selectedId`), never a value derived from those. If props pass through more than three components that do not use them, restructure with composition or context.

## Accessibility in components

- Use the native element: `<button>` for actions, `<a href>` for navigation. A clickable `div` has no focus, no keyboard and no role.
- Every input has a visible `<label>`; icon-only buttons have an `aria-label`.
- Dialogs move focus in when opened, trap it while open and return it on close. For menus, tabs, comboboxes and dialogs, follow the WAI-ARIA authoring pattern or use a headless library that does.
- Announce async results with `role="status"` (polite) or `role="alert"` (immediate).
- Handle loading, empty and error states explicitly; a blank screen is a bug. Use skeletons for content and optimistic updates with rollback for quick mutations.
- Never signal state by color alone, and never remove a focus outline without replacing it.

Read `references/accessibility.md` when building any interactive component. For a full audit of an existing UI, use `ui-audit`.

## View transitions

React's `<ViewTransition>` animates between states using the browser's view transition API. It only fires for updates inside `startTransition`, `useDeferredValue` or a Suspense reveal, and it must be the outermost element of what it animates. Add one only when it communicates something: the same element continuing (shared `name`), data arriving (Suspense reveal), items reordering (keyed list), or moving deeper or back in a hierarchy. Read `references/view-transitions.md` before adding any. For choosing durations and easing, use `motion-craft`.

## Reference files

| Read | When |
|---|---|
| `references/loading-performance.md` | Slow page loads, data fetching on server or client, bundle size, server components and actions |
| `references/runtime-performance.md` | Janky interaction, excess re-renders, hydration problems, hot-path JavaScript, effect and ref patterns |
| `references/composition-and-state.md` | Designing or restructuring reusable components, context and provider design, state placement |
| `references/accessibility.md` | Building interactive components, forms, dialogs, dynamic content |
| `references/view-transitions.md` | Adding page, shared-element, list or Suspense transitions |
| `references/react-native.md` | Any React Native or Expo work |

## Red flags

- `await` on consecutive lines with no dependency between them
- `useEffect` that fetches, or that sets state from props
- A new boolean prop on a component that already has two
- A component declared inside another component's body
- `useState` holding scroll position, pointer position or a value computable from other state
- A server action with no session check
- A whole database record passed to a client component
- `{count && <X />}` with a numeric condition
- `memo` and `useCallback` added without a profile showing the problem

## Done when

- The original measurement was repeated and the number improved, or the change is structural and types, lint and tests pass
- No sequential awaits remain between independent operations on the paths touched
- Heavy or rarely used code is loaded on demand
- Every server action touched validates, authenticates and authorizes
- No state duplicates something derivable, and no effect exists only to sync state
- New variants were added by composing parts, not by adding flags
- Interactive elements are native or follow the ARIA pattern, with loading, empty and error states present
