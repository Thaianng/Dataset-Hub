# Loading performance: waterfalls, bundle, server, client data

Rules for tiers 1 to 4, in priority order. Each has the reason and the case where it does not apply.

## Contents
- 1. Request waterfalls: parallel work, partial dependencies, nested lists, await placement, Suspense boundaries, server component trees
- 2. Bundle size: barrel imports, dynamic imports, load on activation, preload on intent, third-party scripts, analyzable paths
- 3. Server side: server actions, module scope, serialization, request deduplication, cross-request caching, static I/O, post-response work, resource hints
- 4. Client data fetching: server-state cache, global listeners, localStorage
- Checklist

## 1. Request waterfalls

Every sequential `await` adds a full round trip. This is the largest single source of slow pages and usually the cheapest to fix.

### Independent operations run together

```ts
const [user, posts, comments] = await Promise.all([fetchUser(), fetchPosts(), fetchComments()])
```

Use `Promise.allSettled` when one failure should not discard the rest.

### Partial dependencies: chain only what depends

```ts
// Wrong: profile waits for config, which it does not need
const [user, config] = await Promise.all([fetchUser(), fetchConfig()])
const profile = await fetchProfile(user.id)

// Right: profile starts as soon as user resolves
const userPromise = fetchUser()
const profilePromise = userPromise.then((user) => fetchProfile(user.id))
const [user, config, profile] = await Promise.all([userPromise, fetchConfig(), profilePromise])
```

Create every promise as early as its inputs allow, then await them together at the end.

### Nested lists: chain per item

```ts
// Wrong: one slow chat delays the author lookup for all the others
const chats = await Promise.all(chatIds.map((id) => getChat(id)))
const authors = await Promise.all(chats.map((chat) => getUser(chat.author)))

// Right: each item runs its own chain
const authors = await Promise.all(
  chatIds.map((id) => getChat(id).then((chat) => getUser(chat.author))),
)
```

### Await in the branch that needs it

```ts
// Wrong: fetches permissions even when the resource does not exist
const permissions = await fetchPermissions(userId)
const resource = await getResource(resourceId)
if (!resource) return { error: 'Not found' }

// Right
const resource = await getResource(resourceId)
if (!resource) return { error: 'Not found' }
const permissions = await fetchPermissions(userId)
```

Likewise, test the cheap synchronous condition before awaiting a remote flag:

```ts
// Wrong
const flag = await getFlag()
if (flag && isEligible) { /* ... */ }

// Right
if (isEligible) {
  const flag = await getFlag()
  if (flag) { /* ... */ }
}
```

Keep the original order when the synchronous check is itself expensive or depends on the flag.

### Suspense boundaries

Put the fetch in the component that uses the data and wrap it in `<Suspense>`, so static parts of the page stream immediately. To share one fetch between two components, start it in the parent without awaiting, pass the promise down, and unwrap it with `use()`:

```tsx
function Page() {
  const dataPromise = fetchData() // started, not awaited
  return (
    <Suspense fallback={<Skeleton />}>
      <DataDisplay dataPromise={dataPromise} />
      <DataSummary dataPromise={dataPromise} />
    </Suspense>
  )
}

function DataDisplay({ dataPromise }: { dataPromise: Promise<Data> }) {
  const data = use(dataPromise)
  return <div>{data.content}</div>
}
```

Do not add a boundary when the data determines layout, when the content must be in the first HTML for search engines, when the query is fast enough that a skeleton only flashes, or when the jump from fallback to content would shift layout badly. The trade is faster first paint against possible layout shift.

### Server component trees

Server components render parent before child. A parent that awaits delays every child's fetch.

```tsx
// Wrong: Sidebar's fetch starts after the header fetch finishes
export default async function Page() {
  const header = await fetchHeader()
  return <div><div>{header}</div><Sidebar /></div>
}

// Right: both start at once
async function Header() { return <div>{await fetchHeader()}</div> }
async function Sidebar() { return <nav>{(await fetchSidebarItems()).map(renderItem)}</nav> }
export default function Page() { return <div><Header /><Sidebar /></div> }
```

## 2. Bundle size

### Barrel imports

An entry file that re-exports a whole library (`export * from './module'` thousands of times) makes the runtime load every module to give you three icons. Commonly affected: icon sets, component libraries, `lodash`, `date-fns`, `rxjs`, utility hook collections. The import alone can take 200 to 800 ms on each cold start, and slows development builds.

- Next.js 13.5 and later: keep the standard import and add the package to `experimental.optimizePackageImports` (many popular libraries are covered by default). This keeps type safety and editor completion.
- Elsewhere: import from the direct path, after confirming the library publishes types for it. Some icon libraries do not, and the deep import becomes `any`.

### Dynamic imports for heavy components

Anything large and not needed for first paint: editors, charts, maps, markdown renderers, modals with rich content. Use `next/dynamic` (with `ssr: false` for browser-only code) or `React.lazy` plus `<Suspense>`.

### Load on activation

```tsx
useEffect(() => {
  if (enabled && !frames && typeof window !== 'undefined') {
    import('./animation-frames.js')
      .then((mod) => setFrames(mod.frames))
      .catch(() => setEnabled(false))
  }
}, [enabled, frames, setEnabled])
```

The `typeof window` guard keeps the module out of the server bundle. Handle the rejection; a failed chunk load should disable the feature, not crash it.

### Preload on intent

```tsx
const preload = () => { void import('./code-editor') }
<button onMouseEnter={preload} onFocus={preload} onClick={open}>Open editor</button>
```

Also preload when a feature flag or route makes the need likely.

### Defer third-party scripts

Analytics, logging, error tracking, support widgets: load after hydration (`dynamic(..., { ssr: false })`, or the framework's script component with an after-interactive strategy). A raw `<script>` in the head without `defer` or `async` blocks parsing. Use `defer` for scripts that need the DOM or ordering, `async` for independent ones.

### Statically analyzable paths

```ts
// Wrong: the bundler cannot tell which files this may load, so it includes or traces broadly
const PAGES = { home: './pages/home', settings: './pages/settings' } as const
const Page = await import(PAGES[name])

// Right
const PAGES = {
  home: () => import('./pages/home'),
  settings: () => import('./pages/settings'),
} as const
const Page = await PAGES[name]()
```

The same applies to file system paths in server code: `path.join(process.cwd(), 'content/' + kind)` widens what the framework traces into the deployment. Write each final path as a literal in a branch.

## 3. Server side

### Authenticate and validate inside server actions

Order inside an action: parse input with a schema, authenticate, authorize against the specific resource, then mutate. Actions can be invoked directly by anyone who can reach the app, so guards in layouts, pages or middleware are not enough.

```ts
'use server'
const schema = z.object({ userId: z.string().uuid(), name: z.string().min(1).max(100) })

export async function updateProfile(data: unknown) {
  const input = schema.parse(data)
  const session = await verifySession()
  if (!session) throw new Error('Unauthorized')
  if (session.user.id !== input.userId) throw new Error('Forbidden')
  await db.user.update({ where: { id: input.userId }, data: { name: input.name } })
}
```

### No request data in module scope

```tsx
// Wrong: overlapping requests overwrite each other
let currentUser: User | null = null
export default async function Page() {
  currentUser = await auth()
  return <Dashboard />
}

// Right
export default async function Page() {
  const user = await auth()
  return <Dashboard user={user} />
}
```

Module scope on the server is process-wide memory. It is fine for immutable configuration, static assets loaded once, and caches deliberately keyed for cross-request use.

### Serialize less across the boundary

- Pass the fields a client component reads, not the record.
- Serialization deduplicates by reference, not by value. Passing `items` and `items.toSorted()` sends the data twice (fully, for arrays of primitives). Send it once and sort, filter or map on the client. The exception is a transformation that is expensive or whose input the client does not need.

### Deduplicate within a request

```ts
import { cache } from 'react'

export const getCurrentUser = cache(async () => {
  const session = await auth()
  if (!session?.user?.id) return null
  return db.user.findUnique({ where: { id: session.user.id } })
})
```

Ten components calling `getCurrentUser()` in one request run one query. Arguments are compared with `Object.is`, so pass primitives; `getUser({ uid: 1 })` misses the cache every time. Next.js already memoizes identical `fetch` calls within a request, so `cache()` is for database queries, auth checks, file reads and computation.

### Cache across requests

`React.cache()` lasts one request. For data reused by consecutive requests (a user record read by several endpoints within seconds), use an in-memory LRU with a size limit and a short TTL (for example 1000 entries, five minutes) when instances are long-lived and shared, or an external cache when each invocation is isolated. Key by everything that changes the result, including the user or tenant.

### Hoist static I/O

Fonts, logos, templates and configuration that are identical for every request are read once at module level, not inside the handler.

```ts
// Wrong: reads the font on every request
export async function GET() {
  const font = await readFile('./fonts/Inter.ttf')
  return render(font)
}

// Right: started once, awaited per request
const fontPromise = readFile('./fonts/Inter.ttf')
export async function GET() {
  return render(await fontPromise)
}
```

Not for per-user assets, files that change at runtime, very large files, or secrets you do not want held in memory.

### Work after the response

```ts
import { after } from 'next/server'

export async function POST(request: Request) {
  await updateDatabase(request)
  after(async () => { await logUserAction(/* ... */) })
  return Response.json({ status: 'success' })
}
```

For analytics, audit logs, notifications and cache invalidation. The callback runs even if the response fails or redirects.

### Resource hints from the server

React DOM's `prefetchDNS`, `preconnect`, `preload`, `preloadModule` and `preinit` can be called in server components so the browser starts work before it parses the HTML.

| Call | For |
|---|---|
| `prefetchDNS(origin)` | A third-party origin you will contact later |
| `preconnect(origin)` | An API or CDN you will fetch from right away |
| `preload(href, { as })` | A font, stylesheet or image this page needs |
| `preloadModule(href)` | A module for the likely next navigation |
| `preinit(href, { as })` | A stylesheet or script that must run early |

## 4. Client data fetching

### Use a server-state cache

```tsx
// Wrong: every instance fetches; no caching, revalidation or deduplication
const [users, setUsers] = useState([])
useEffect(() => { fetch('/api/users').then((r) => r.json()).then(setUsers) }, [])

// Right
const { data: users, error, isLoading } = useSWR('/api/users', fetcher)
```

SWR and TanStack Query both deduplicate by key, cache, revalidate and expose loading and error state. Use whichever the project has. Mark data that never changes as immutable so it is not refetched on focus, and use the library's mutation API so the cache updates with the write.

Keep the distinction between "first load in progress" and "loaded with zero items". Show the empty state only after a successful response, and keep showing stale data during a background refetch.

### Global listeners

- N components each adding a `keydown` or `resize` listener means N listeners. Register one shared listener (a module-level registry or a subscription hook) and dispatch to the callbacks.
- `{ passive: true }` on touch and wheel listeners that only observe. Without it the browser must wait for the handler before scrolling. Leave it off only where the handler calls `preventDefault()`, as in a custom gesture.

### localStorage

```ts
const VERSION = 'v2'

function saveConfig(config: { theme: string; language: string }) {
  try {
    localStorage.setItem(`userConfig:${VERSION}`, JSON.stringify(config))
  } catch {
    // private browsing, quota exceeded, or storage disabled
  }
}

function loadConfig() {
  try {
    const raw = localStorage.getItem(`userConfig:${VERSION}`)
    return raw ? JSON.parse(raw) : null
  } catch {
    return null
  }
}
```

- Version the key so a schema change does not read old shapes; migrate and delete the old key.
- Store the two or three fields the UI needs, never a whole server object, which tends to include tokens and internal flags.
- Storage and `document.cookie` are synchronous. In hot paths, cache reads in a module-level `Map` and invalidate on the `storage` event and on `visibilitychange`.

## Checklist

- [ ] No consecutive awaits between independent operations
- [ ] Dependent calls chained per item, not per batch
- [ ] Fetches live in the component that uses the data, behind Suspense where the shell can render first
- [ ] No barrel imports from large libraries without the framework optimization
- [ ] Heavy and rarely used components are dynamic imports, preloaded on intent
- [ ] Third-party scripts load after hydration
- [ ] Every server action validates, authenticates and authorizes
- [ ] Client components receive only the fields they use
- [ ] Repeated server queries are wrapped in `cache()`; no request data in module scope
- [ ] Client fetching goes through the project's server-state cache
- [ ] Storage access is versioned, minimal and guarded
