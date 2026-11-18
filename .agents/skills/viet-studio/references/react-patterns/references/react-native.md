# React Native and Expo

The highest-value rules, ordered by impact. Everything in the main skill about derived state, updater functions, composition and state placement applies unchanged. What is different on mobile: a rendering mistake can crash the app, lists are the main performance surface, and animation must stay off the JavaScript thread.

Library and API names here change between SDK releases. Check the installed version's documentation before relying on a specific prop or import path, and install native packages with the SDK-aware installer (`npx expo install`) so versions match.

## Crashes first

**Strings must be inside a text component.** A bare string as a child of a view is a runtime crash.

**Never use `&&` with a value that can be `0` or `''`.** On the web it renders a stray `0`; here it renders text outside a text component and crashes in production.

```tsx
// Wrong: crashes when count is 0 or name is ''
{count && <Text>{count} items</Text>}
{name && <Text>{name}</Text>}

// Right
{count > 0 ? <Text>{count} items</Text> : null}
{name ? <Text>{name}</Text> : null}
```

Turn on the lint rule that flags leaked renders. A component that accepts either a string or elements as children must not exist: give text its own part (`<Button><ButtonIcon /><ButtonText>Save</ButtonText></Button>`).

## Lists

Lists are where most jank comes from.

1. **Virtualize every scrolling list**, including short ones. A scroll view with mapped children mounts everything up front. Use `FlatList`, or a recycling list such as FlashList or LegendList for long or heavy lists.
2. **Keep object references stable.** Virtualization uses reference identity to decide what changed. Mapping or filtering the data into new objects on each render re-renders every visible row. Sorting into a new array is fine as long as the item objects inside are the same ones.

```tsx
// Wrong: new objects on every keystroke
<List data={items.map((item) => ({ ...item, isSelected: item.id === selectedId }))} />

// Right: pass the stable data; let each row read what it needs
<List data={items} renderItem={({ item }) => <Row item={item} />} />
// Row subscribes to `selectedId === item.id` through a store selector
```

3. **Pass primitives to rows** (`id`, `title`, `imageUrl`) so shallow comparison works, and do not build objects or style objects inline in `renderItem`.
4. **One callback for the whole list.** Create the handler once at the list level and let rows call it with their ID, instead of a new closure per row per render.
5. **Rows are cheap.** No data fetching, no heavy computation, few hooks, minimal context reads inside a row. Fetch in the parent and pass values down; for shared values use a store selector rather than context, so toggling one item re-renders one row.
6. **Mixed row layouts need item types.** Give each item a `type` and tell the list (`getItemType`), so a header cell is never recycled into an image cell.
7. **Images in rows are thumbnails.** Request an image at about twice the display size from the server or image CDN, through an image component with caching. Full-resolution images in a list exhaust memory.

With React Compiler enabled, `memo` and `useCallback` are unnecessary, but the reference-stability rules still hold.

## Animation and gestures

Two runtimes exist: the one where React renders, and the UI thread where frames are produced. An animation that touches the first stutters whenever the app is busy. A stutter that is invisible on a new phone in development is 20 frames per second on a three-year-old Android in release.

- **Use Reanimated, not the core `Animated` API.** Worklets run on the UI thread and keep running while JavaScript is busy; core `Animated` cannot be driven by a gesture without crossing threads. Gestures come from Gesture Handler (`GestureDetector`), not `PanResponder`.
- **Animate `transform` and `opacity` only.** `width`, `height`, `margin`, `padding`, `top`, `left` and `gap` rerun layout every frame for the node and its siblings. The one exception is an absolutely positioned element with no children, such as a progress fill.
- **Never call `setState` from a gesture or scroll handler.** One React render per frame is the largest cause of jank. Keep the value in a shared value and read it in an animated style.

```tsx
// Wrong: renders on every scroll event
const [y, setY] = useState(0)
<ScrollView onScroll={(e) => setY(e.nativeEvent.contentOffset.y)} />

// Right
const y = useSharedValue(0)
const onScroll = useAnimatedScrollHandler((e) => { y.set(e.contentOffset.y) })
<Animated.ScrollView onScroll={onScroll} />
```

- **Do not hop back to the React runtime inside per-frame callbacks.** Schedule that call from the gesture's end, or from a reaction that fires when a threshold is crossed.
- **Do not read or write shared values during render.** Touch them in worklets, handlers and effects. Prefer the `.get()` and `.set()` methods over `.value`; the compiler cannot see through property access.
- **Store the state, derive the visual.** Keep `pressed` (0 or 1) and interpolate scale and opacity from it, instead of storing `scale`. Derive one shared value from another with a derived value; reserve reactions for side effects such as haptics.
- **A finger was involved: use a spring,** which carries velocity through an interruption. Otherwise use timing with ease-out for entering and exiting, ease-in-out for moving on screen, linear for constant motion. Never ease-in on UI.
- **Durations:** press feedback 100 to 150 ms, small state changes 150 to 200 ms, sheets and drawers a spring of about 300 ms. Leave screen transitions at the platform default.
- **Never start from `scale(0)`.** Start around 0.9 to 0.97 with opacity 0.
- **Do not animate shadow elevation or blur intensity** on Android; each frame re-renders the effect. Cross-fade the opacity of a pre-rendered layer.
- **Reduced motion ships with the animation.** Check the system setting and replace movement with a fade or nothing.

Decide whether to animate at all by frequency: things done a hundred times a day (tab switches, typing, scrolling, toggles) get no custom animation; things done tens of times get something under 150 ms; occasional things (sheets, modals, toasts) get a standard animation; delight is for rare moments. Tab switches never slide, because tabs are peers and a slide implies depth.

For the craft of motion beyond these mechanics, use `motion-craft`.

## Press and touch

- There is no hover. Show feedback on press-in and commit on press-out; waiting for the tap to finish feels dead.
- Use `Pressable`, not `TouchableOpacity` or `TouchableHighlight`. Inside a scrolling list, use Gesture Handler's `Pressable` together with its `ScrollView` so gestures coordinate.
- Button-like elements scale to about 0.97 on press. Full-width rows highlight their background instead; a scaling row looks like the screen is squashing.
- Minimum touch target 44 by 44 points on iOS and 48 dp on Android. If the visual is smaller, extend the hit area with `hitSlop`; do not enlarge the visual.
- Haptics (`expo-haptics`), sparingly: a selection tick when a value passes a step, a light impact when something snaps into place, a medium impact for a heavy or destructive action.

## Navigation

- **Use native navigators.** The native stack (`@react-navigation/native-stack`, which Expo Router's `Stack` uses by default) and native tabs use the platform's own controllers: correct gestures, large titles, scroll-to-top on tab tap, safe areas and accessibility come for free. Avoid the JavaScript-implemented `@react-navigation/stack` and JavaScript tab bars when native feel matters.
- **Use the native header** (title, search bar, buttons) through screen options instead of drawing your own; set the title on the stack, not as a text element on the page.
- **Modals and sheets are routes** presented with `presentation: 'modal'` or `'formSheet'`, not JavaScript bottom-sheet components. Swipe to dismiss, keyboard avoidance and accessibility then behave correctly.
- **Menus are native** (context menus, dropdowns), through a library that wraps the platform menus.
- With file-based routing: route files live in the routes directory and nothing else does (no components, types or utilities there); one route must match `/`; delete old route files when restructuring.

## Layout and platform conventions

- **Safe areas:** set `contentInsetAdjustmentBehavior="automatic"` on the root scroll view or list of a screen rather than wrapping in a safe-area view or adding manual padding. For space that changes (keyboard, toolbars), adjust `contentInset` and `scrollIndicatorInsets` instead of padding, which forces layout.
- **Do not use the `SafeAreaView` exported by core React Native;** where you need insets directly, use `react-native-safe-area-context`.
- **A screen with a list as its root has no outer scroll view.** The list is the scroll container.
- **Spacing:** `gap` between siblings, `padding` inside a container, margins rarely. Pad a scroll view through `contentContainerStyle`.
- **Corners:** `borderCurve: 'continuous'` with `borderRadius`, except for capsules.
- **Shadows:** the CSS-style `boxShadow` prop, not the legacy per-platform shadow and elevation props.
- **Sizing:** flexbox and `useWindowDimensions`; not the static dimensions API, which does not update.
- **Measuring a view:** measure synchronously in a layout effect for the first value and use `onLayout` for changes; update state with an updater that returns the previous object when nothing changed.
- **Type:** few font sizes; build hierarchy with weight and color. Tabular numerals for counters. Mark copyable data and error messages as selectable text.
- **Follow each platform's own design language.** Do not put a floating action button or ripple in an iOS layout, or hand-built iOS chrome on Android. Use the platform's semantic colors so light and dark modes follow the system.
- **Keyboard:** `keyboardShouldPersistTaps="handled"` on scrollable forms and search results, so the first tap reaches the control. A form's primary action must never sit under the keyboard; for UI that follows the keyboard frame by frame use `react-native-keyboard-controller` rather than keyboard event listeners plus state.

## Images and fonts

- Use `expo-image` rather than the core `Image`: blur-hash or thumbnail placeholder, a short fade-in, a disk and memory cache policy, and a recycling key in lists.
- For a tap-to-fullscreen gallery, use a native-backed lightbox rather than a custom modal.
- Embed fonts at build time through the `expo-font` config plugin instead of `useFonts` or `Font.loadAsync` at startup; rebuild the native app after adding one.

## Data and screen states

- Fetch through a server-state cache (TanStack Query or SWR), the same as on the web.
- **Every data screen has four states: loading, error, empty, content,** and they can overlap. Empty means resolved with zero items; do not show it during the first load. Give the list a designed empty component that says why and offers the next action.
- **A failed refresh keeps the stale content** and shows a non-blocking error with retry. Distinguish first load from background refetch.
- **Gate on hydration.** When the first screen or a redirect depends on persisted state (auth token, onboarding flag), render the splash until that state has loaded, or the wrong screen flashes.
- **Saves preserve work.** Disable repeat submission while pending; on failure keep the draft, show the error inline and allow retry; dismiss only after success.
- **Secrets:** tokens go in `expo-secure-store` (the keychain and keystore), not AsyncStorage. Any `EXPO_PUBLIC_` environment variable is inlined into the app at build time and readable by anyone; never put a secret there.
- Check the response status; `fetch` does not reject on a 4xx or 5xx.

## Project setup

- Start in Expo Go and move to a custom development build only when a native module, app extension or native configuration requires it.
- In a monorepo, a package with native code must be a direct dependency of the app package, or autolinking will not find it. Keep one exact version of each dependency across packages.
- Hoist `Intl` formatters and other expensive objects to module scope.

## Verifying

Judge performance and feel on a release build on the slowest device you support. The simulator and development mode both mislead. Walk each screen's main task including one failure and recovery, with long titles, missing images, empty results, the keyboard open, and both color schemes.

## Checklist

- [ ] No bare strings outside text components; no `&&` on values that can be `0` or `''`
- [ ] Every scrolling list is virtualized, with stable item references and primitive props to rows
- [ ] Rows do no fetching and little work; mixed layouts declare item types; row images are thumbnails
- [ ] Animations use transform and opacity on the UI thread; no `setState` in scroll or gesture handlers
- [ ] Finger-driven motion uses springs; reduced motion is handled
- [ ] Touch targets meet 44 pt and 48 dp; feedback starts on press-in
- [ ] Stacks, tabs, headers, sheets and menus are native
- [ ] Safe areas come from content inset adjustment; spacing uses gap and padding
- [ ] Loading, error, empty and content states exist; stale content survives a failed refresh
- [ ] Tokens are in secure storage; nothing secret in an `EXPO_PUBLIC_` variable
- [ ] Checked on a release build on a slow device
