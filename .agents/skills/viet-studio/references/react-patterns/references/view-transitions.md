# React view transitions

`<ViewTransition>` declares what animates. A transition (`startTransition`, `useDeferredValue`, or a Suspense boundary resolving) decides when. CSS classes decide how. React calls the browser's `document.startViewTransition` for you; never call it yourself. Browsers without support skip the animation and show the new state.

For when motion is warranted at all and how to choose durations and easing, use `motion-craft`. This file is the React mechanics.

## Availability

- Next.js App Router: works with no configuration, because the router ships a React build that includes it and every navigation is already a transition. Do not install a canary React into a Next.js app.
- Without Next.js: needs a React version in which `ViewTransition` and `addTransitionType` are stable. Check the installed version's documentation before relying on them.
- Browsers: recent Chromium, Firefox and Safari. Check current support tables if older browsers matter; unsupported browsers degrade to no animation.

Read the installed framework's own guide before editing; API names and flags in this area have changed between releases.

## What to animate, in order

Every boundary should communicate continuity or a spatial relationship. If you cannot say what it communicates, leave it out. Implement every pattern that applies, in this order:

| Priority | Pattern | Communicates |
|---|---|---|
| 1 | Shared element (`name`) | The same thing, going deeper |
| 2 | Suspense reveal | Data arrived |
| 3 | List identity (keyed items) | Same items, new arrangement |
| 4 | Enter and exit | Something appeared or left |
| 5 | Route change | Moving to another place |

| Navigation | Animation |
|---|---|
| Hierarchical, list to detail | Directional, keyed on a `nav-forward` or `nav-back` type |
| Ordered sequence, previous and next | Directional: next from the right, previous from the left |
| Lateral, tab to tab | A plain cross-fade or none. A slide would imply depth that is not there |
| Background refresh or revalidation | None |

## Core rules

**Only transitions animate.** A plain `setState` does not. Wrap the update in `startTransition`, derive it with `useDeferredValue`, or let a Suspense boundary resolve. `flushSync` skips animation.

**The boundary must be outermost.** Enter and exit fire only when `<ViewTransition>` sits before any DOM node of what it wraps.

```tsx
// Works
<ViewTransition enter="fade-in" exit="fade-out"><div>Content</div></ViewTransition>

// Broken: the div wraps the boundary, so enter and exit never fire
<div><ViewTransition enter="fade-in" exit="fade-out"><div>Content</div></ViewTransition></div>
```

**Four triggers:**

| Trigger | Fires when |
|---|---|
| `enter` | The boundary is first inserted during a transition |
| `exit` | The boundary is removed during a transition |
| `update` | DOM changes inside it, or it moves or resizes because a sibling changed |
| `share` | A named boundary unmounts and another with the same `name` mounts in the same transition |

**Prop values:** `"auto"` (browser cross-fade), `"none"` (off), a class name (your CSS), or an object mapping transition types to those. `default` sets every trigger not listed.

**Use `default="none"` deliberately.** A bare boundary cross-fades on every transition in the tree: Suspense resolves, deferred updates, background revalidation. Put `default="none"` on page-level and named boundaries and opt in to the triggers you want. But it also turns off `update` and `share`, so keyed list items and content that should glide when a sibling resizes stay bare or set `update="auto"`, and a named pair needs an explicit `share`.

## Patterns

### Enter and exit

```tsx
{show ? <ViewTransition enter="fade-in" exit="fade-out"><Panel /></ViewTransition> : null}
```

Always pair `enter` with `exit`; otherwise the old content vanishes while the new animates in.

### List reorder

```tsx
{items.map((item) => (
  <ViewTransition key={item.id}><ItemCard item={item} /></ViewTransition>
))}
```

Change the order inside `startTransition`. No wrapper element between the list and the boundaries. Drive the order from committed state, not an optimistic value, which resolves before the snapshot is taken.

Content below a list that grows or shrinks jumps to its new position unless it is itself inside a bare `<ViewTransition>`.

### Suspense reveal

```tsx
// Cross-fade
<ViewTransition><Suspense fallback={<Skeleton />}><Content /></Suspense></ViewTransition>

// Directional
<Suspense fallback={<ViewTransition exit="slide-down"><Skeleton /></ViewTransition>}>
  <ViewTransition enter="slide-up" default="none"><Content /></ViewTransition>
</Suspense>
```

Use plain string props here, not type maps: a Suspense reveal is its own transition and carries no navigation type. If the same element (a title, a search box) appears in both fallback and content, it flickers; render it outside the boundary or give both copies the same `viewTransitionName` style.

### Shared element

```tsx
// List view
<ViewTransition name={`photo-${photo.id}`} share="morph" default="none">
  <img src={photo.thumb} alt={photo.alt} />
</ViewTransition>

// Detail view: the same name
<ViewTransition name={`photo-${photo.id}`} share="morph">
  <img src={photo.full} alt={photo.alt} />
</ViewTransition>
```

- Names are globally unique at any moment. Build them from IDs. A reusable component with a fixed name that renders in a list and in a modal at once breaks the pair; pass the name in.
- Both sides must be rendered in the same transition. If the destination is still behind a Suspense fallback, no pair forms. Render the shared element above the data boundary, or prefetch and cache so it is ready when navigation commits.
- `share` wins over `enter` and `exit`. Where no pair forms on some navigation path, enter and exit run instead, so decide what those should be.
- Do not fade the page out while a shared element is morphing; the source dissolves mid-flight. Use a directional exit or none.

A list item that is both reorderable and a shared-element source needs two boundaries: an outer keyed one for list identity and an inner named one for the morph.

### Directional navigation with types

```tsx
// Trigger
startTransition(() => {
  addTransitionType('nav-forward')
  router.push(`/items/${id}`)
})

// Each page component, not the layout
<ViewTransition
  enter={{ 'nav-forward': 'nav-forward', 'nav-back': 'nav-back', default: 'none' }}
  exit={{ 'nav-forward': 'nav-forward', 'nav-back': 'nav-back', default: 'none' }}
  default="none"
>
  <Page />
</ViewTransition>
```

- Type maps need a `default` key (TypeScript enforces it).
- Extract the map into one wrapper component so pages do not repeat it.
- The browser's back and forward buttons and `router.back()` carry no types, so typed animations fall to `default`. Untyped shared-element morphs still run.
- Recent Next.js versions accept the types directly on links and router calls (a `transitionTypes` prop or option), which also works from server components. If the installed version lacks it, use the `startTransition` form above.

### Force a re-enter

```tsx
<ViewTransition key={searchParams.toString()} enter="slide-up" default="none"><ResultsGrid /></ViewTransition>
```

Changing the key of a boundary that wraps `<Suspense>` remounts it and refetches.

## Persistent elements

A header, sidebar or player that stays on screen across navigations must be lifted out of the page snapshot, or it slides with the page:

```tsx
<header style={{ viewTransitionName: 'site-header' }}>...</header>
```

```css
::view-transition-group(site-header) { animation: none; z-index: 10; }
```

A raw `viewTransitionName` only isolates an element; it does not make React animate it. The name must be a real, unique one: `view-transition-name: none` is the CSS default and leaves the element in the page snapshot. Naming an interactive element has a cost, because named elements are skipped by hit-testing while a transition runs, so clicks fall through to whatever is underneath.

## Layouts and nesting

- When a parent boundary mounts or unmounts as one unit together with boundaries nested inside it, only the outermost animates. A boundary in a layout that wraps `{children}` therefore silences page-level enter and exit. Put route boundaries in pages.
- Layouts persist across navigations, so their own enter and exit fire only on first mount. Type maps in a layout do nothing.
- Per-item staggered entry during a page navigation is not available with nested boundaries for the same reason.
- Between dynamic segments of the same route (`/collection/a` to `/collection/b`), enter and exit do not fire reliably. Use `key={slug}` with a stable `name` and `share="auto"`.

## CSS

```css
:root {
  --vt-exit: 150ms;
  --vt-enter: 210ms;
  --vt-move: 400ms;
}

@keyframes vt-fade { from { opacity: 0; } to { opacity: 1; } }
@keyframes vt-slide { from { translate: var(--vt-offset); } to { translate: 0; } }

::view-transition-old(.fade-out) { animation: var(--vt-exit) ease-in vt-fade reverse; }
::view-transition-new(.fade-in)  { animation: var(--vt-enter) ease-out var(--vt-exit) both vt-fade; }

::view-transition-old(.nav-forward) {
  --vt-offset: -60px;
  animation: var(--vt-exit) ease-in both vt-fade reverse, var(--vt-move) ease-in-out both vt-slide reverse;
}
::view-transition-new(.nav-forward) {
  --vt-offset: 60px;
  animation: var(--vt-enter) ease-out var(--vt-exit) both vt-fade, var(--vt-move) ease-in-out both vt-slide;
}
::view-transition-old(.nav-back) {
  --vt-offset: 60px;
  animation: var(--vt-exit) ease-in both vt-fade reverse, var(--vt-move) ease-in-out both vt-slide reverse;
}
::view-transition-new(.nav-back) {
  --vt-offset: -60px;
  animation: var(--vt-enter) ease-out var(--vt-exit) both vt-fade, var(--vt-move) ease-in-out both vt-slide;
}

::view-transition-group(.morph) { animation-duration: var(--vt-move); }

@media (prefers-reduced-motion: reduce) {
  ::view-transition-old(*),
  ::view-transition-new(*),
  ::view-transition-group(*) {
    animation-duration: 0s !important;
    animation-delay: 0s !important;
  }
}
```

The pseudo-elements are `::view-transition-old(.class)` for the outgoing snapshot, `::view-transition-new(.class)` for the incoming one, and `::view-transition-group(.class)` for the container that moves and resizes. The exit runs first and the enter is delayed by the exit's duration so they do not overlap. The reduced-motion block is not optional.

Starting durations: a direct toggle 100 to 200 ms, a route slide 150 to 250 ms, a Suspense reveal 200 to 400 ms, a shared-element morph 300 to 500 ms. Keep them short: the transition overlay is fixed and its snapshots do not scroll, so the page feels frozen while one runs.

## Adding transitions to an existing app

1. **Audit.** List every link and programmatic navigation, every Suspense boundary and what its fallback shows, every page, every persistent element, and every visual that appears on both sides of a navigation. Classify each navigation as hierarchical, lateral or sequential.
2. **Add the CSS** you need, starting with reduced motion.
3. **Isolate persistent elements.**
4. **Add directional transitions** to hierarchical navigations: a type on the trigger, a typed boundary in each page.
5. **Add Suspense reveals.**
6. **Add shared elements,** noting for each which navigations form a pair and what happens on those that do not.
7. **Walk every navigation in the audit,** in a production build with a cold cache (development does not prefetch, which changes what is ready at commit). For each: did the expected animation play, did anything else animate, did persistent elements stay still?

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| Nothing animates | The update is not in a transition, or a DOM node wraps the boundary |
| Unrelated content cross-fades | A bare boundary. Add `default="none"` and opt in |
| Shared morph never fires | `default="none"` with no `share` prop, or a type-keyed `share` on a navigation that added no type |
| Error about duplicate names | Two boundaries with the same `name` mounted at once. Derive names from IDs |
| Page enter and exit do not run | A layout-level boundary wraps the pages. Remove it |
| Only updates animate, never enter or exit | The boundary itself is not conditionally rendered. Render it conditionally or put it under Suspense |
| Suspense reveal does not animate | It uses a type map. Use string props |
| Enter runs although the fallback never showed | The content boundary was the topmost entering node on navigation. Put a host element directly outside that Suspense |
| Section under a list jumps | It is outside any boundary, or its boundary has `default="none"` |
| Back button has no slide | Traversals carry no types. Expected |
| List reorder does not animate with optimistic state | Use committed state for the order |
| Rounded corners vanish mid-transition | Put `border-radius` on the captured element itself |
| A blurred backdrop flickers | Name the element, then hide its old snapshot (`::view-transition-old(name) { display: none }`) and set `animation: none` on the new one |
| An open popover flickers or stops responding | It was captured in the root snapshot. Portal it and give it its own name; brief dead clicks during the transition remain |
| Rapid updates skip states | Updates during an animation are batched: A, B, C, D plays as B to D |
| Scroll jumps on navigation to a hash | Navigate without the hash and scroll in code afterwards |
