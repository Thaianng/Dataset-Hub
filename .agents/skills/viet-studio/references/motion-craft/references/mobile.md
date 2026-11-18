# Mobile motion

Two parts: React Native with Reanimated, and the rules that stop a mobile web page from feeling like a website. Three facts shape both. There is no hover, so every hover affordance must be redesigned as press, position or nothing. The finger is on the element, so interruption and velocity hand-off are the baseline rather than polish. And the frame budget on a 120Hz phone is about 8ms.

Contents: part 1 React Native (gate, tool, properties, timing, threads, press, haptics, reduced motion, setup traps, recipes, never-ship list), part 2 mobile web (symptom table, baseline, verification).

## Part 1: React Native and Reanimated

### Should it animate

| Frequency | Decision |
| --- | --- |
| Constant: tab switches, keyboard open and close, scrolling, settings toggles | Platform default or nothing |
| Tens of times a day: press feedback, row selection | Under 150ms, or nothing |
| Occasional: sheets, modals, toasts, onboarding steps | Standard |
| Rare: success, empty-state illustration, celebration | Room for delight |

Tabs never slide. They are peers, and a slide implies a hierarchy the user then pays for dozens of times a session.

### Pick the tool, cheapest first

| Need | Tool |
| --- | --- |
| State-driven change with no gesture (press, toggle, colour) | Reanimated CSS transition (`transitionProperty` in the style) |
| Loop, multi-stage, plays on mount | Reanimated CSS animation (keyframes) |
| Mount, unmount, list reflow | Layout animations (`entering`, `exiting`, `itemLayoutAnimation`) |
| Anything a finger touches or scroll drives | `useSharedValue` + `Gesture` + `useAnimatedStyle` |
| Screen to screen | Native stack options. Never rebuild a screen transition in script |
| A sheet that is its own screen | The native form-sheet presentation with detents |
| Tab bar, context menu, large-title header, pull to refresh | The platform component |
| UI that follows the keyboard | A keyboard controller library that reports the keyboard's real position per frame |
| Illustration or celebration | Lottie, for illustration only, never for UI state |

A worklet for a two-state toggle is the mobile version of installing a motion library for a fade. Use core `Animated` for nothing a finger touches, and `PanResponder` for nothing at all.

In an Expo project install animation packages through the Expo installer so versions match the SDK; a mismatched Reanimated or worklets version is a common cause of "nothing animates".

### Properties

- `transform` and `opacity` are free. `width`, `height`, `margin`, `padding`, `flex`, `top`, `left`, `gap` re-run layout for the node and its siblings every frame.
- One exception: an absolutely positioned element with no children (a tab pill, a progress fill). It is out of flow, and animating `width` keeps the corner radius that `scaleX` would smear.
- `transform` is an array and order matters. `[{ translateY }, { scale }]` moves then scales; reversed, the translation is scaled too.
- Do not animate Android `elevation` or a blur view's intensity; both re-render every frame. Crossfade the opacity of a static pre-shadowed or pre-blurred layer.
- Never animate to a hard-coded height. Text scales with the system font setting, so measure with `onLayout` or use a transform.
- Never `scale(0)`. Enter from 0.9 to 0.97 with opacity 0.

### Timing or spring

If a finger was involved, use a spring. Everything else uses timing.

| Interaction | Spring config |
| --- | --- |
| Default settle, no overshoot | `{ duration: 400, dampingRatio: 1 }` |
| Snap back or reposition after a drag | `{ duration: 400, dampingRatio: 0.8, velocity }` |
| Sheet or drawer | `{ duration: 300, dampingRatio: 0.8, velocity }` |
| Must not pass a hard edge | add `overshootClamping: true` |

Overshoot only when the gesture carried momentum. A menu that faded in must not bounce; a card that was flicked may.

```js
import { Easing, cubicBezier } from "react-native-reanimated";

const EASE_OUT = Easing.bezier(0.23, 1, 0.32, 1);       // withTiming: enter, exit
const EASE_IN_OUT = Easing.bezier(0.77, 0, 0.175, 1);   // withTiming: travel on screen
const EASE_SHEET = Easing.bezier(0.32, 0.72, 0, 1);     // withTiming: sheet
const CSS_EASE_OUT = cubicBezier(0.23, 1, 0.32, 1);     // transitionTimingFunction in a style
```

Reanimated's CSS-style properties take the `cubicBezier()` helper, not a `"cubic-bezier(...)"` string; `withTiming` takes `Easing.bezier()`.

| Element | Duration |
| --- | --- |
| Press feedback | 100 to 150ms |
| Toggle, chip, small state change | 150 to 200ms |
| Sheet, modal, drawer | Spring, about 300ms perceived |
| Screen transition | Platform default; do not override |

### Keep it off the JS thread

This is where most React Native motion fails.

- Never `setState` from a gesture or scroll handler. Shared value into `useAnimatedStyle`, and React never re-renders.
- Never call back to the React runtime per frame (`scheduleOnRN`, formerly `runOnJS`, inside `onUpdate`). Do it in `onEnd`, or from `useAnimatedReaction` when a value crosses a threshold.
- Never read or write a shared value during render. Touch it only in worklets, handlers and effects, through `.get()` and `.set()`.
- A function called from a worklet needs `"worklet"` as its first line, or it throws on device while working in the debugger.
- In a scroll-driven interpolation always clamp (`Extrapolation.CLAMP`); without it values run past their range and elements reappear inverted.
- Collapse a header by translating content inside a fixed-height clipped container, never by animating its height, which re-lays-out everything below on every scroll frame.

### Press, not hover

- Feedback on press-in, commit on press-out.
- `scale: 0.97` over 100 to 150ms on button-like pressables. Full-width list rows highlight their background instead.
- Minimum target 44pt on iOS and 48dp on Android. If the visual is smaller add `hitSlop`; do not grow the visual.
- Set `pressRetentionOffset` so a finger drifting a few points does not cancel the press.
- Android ripple only in a Material-styled app; in a custom design use the same scale on both platforms.

### Haptics

| Moment | Feedback |
| --- | --- |
| A value ticks past a step (picker, slider detent, segmented control) | Selection |
| Something snaps home, a detent catches, a drag commits | Light impact |
| A heavy object lands, a destructive action fires | Medium impact |
| Operation succeeded or failed | Success or error notification |

Fire it on the same frame as the visual cause, not when the animation finishes. One per user action; never on scroll, per frame, or on an entrance the user did not cause. Never the only feedback: many users have haptics off and much Android hardware is silent. From a worklet, schedule the haptic call back to the React runtime.

### Reduced motion

```jsx
import { useReducedMotion, ReduceMotion, withSpring } from "react-native-reanimated";

const reduced = useReducedMotion();
// or per animation:
withSpring(0, { duration: 300, dampingRatio: 0.8, reduceMotion: ReduceMotion.System });
```

Keep opacity and colour changes that explain state; drop translation, scale, parallax and overshoot. Screen transitions become a fade.

### Setup that silently breaks motion

- The gesture root view must wrap the app, or gestures do nothing with no error.
- A pan inside a scroll view must declare its axis (`activeOffsetX` or `activeOffsetY` of about 10), or it steals the scroll and the list feels broken.
- On high-refresh iPhones third-party animation can be capped at 60fps unless the app's Info.plist enables `CADisableMinimumFrameDurationOnPhone`; confirm it is set.
- A development build's JS thread is slow enough to hide the problems you are looking for, and the simulator hides the rest. Judge feel on a release build on the slowest device you support.

### Recipe: press feedback

```jsx
import Animated, { cubicBezier } from "react-native-reanimated";
import { Pressable, StyleSheet } from "react-native";
import { useState } from "react";

export function PressableScale({ onPress, children }) {
  const [pressed, setPressed] = useState(false);
  return (
    <Pressable onPress={onPress} onPressIn={() => setPressed(true)} onPressOut={() => setPressed(false)}
      hitSlop={12} pressRetentionOffset={16}>
      <Animated.View style={[styles.box, pressed && styles.pressed]}>{children}</Animated.View>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  box: {
    transform: [{ scale: 1 }],
    transitionProperty: "transform",
    transitionDuration: "120ms",
    transitionTimingFunction: cubicBezier(0.23, 1, 0.32, 1),
  },
  pressed: { transform: [{ scale: 0.97 }] },
});
```

State is fine here: it changes twice per press, not per frame.

### Recipe: sheet you can drag to dismiss

Use the native form sheet when the sheet is its own destination. Build this only when it must live inside an existing screen.

```jsx
function project(velocity, rate = 0.998) { "worklet"; return ((velocity / 1000) * rate) / (1 - rate); }
function rubberband(over, dim, c = 0.55) { "worklet"; return (over * dim * c) / (dim + c * Math.abs(over)); }

const translateY = useSharedValue(0);
const start = useSharedValue(0);

const pan = useMemo(() => Gesture.Pan()
  .activeOffsetY([-10, 10])
  .onStart(() => { start.set(translateY.get()); })              // continue from the on-screen value
  .onUpdate((e) => {
    const next = start.get() + e.translationY;
    translateY.set(next >= 0 ? next : -rubberband(-next, HEIGHT));
  })
  .onEnd((e) => {
    if (translateY.get() + project(e.velocityY) > HEIGHT * 0.4) {
      translateY.set(withSpring(HEIGHT,
        { duration: 300, dampingRatio: 1, velocity: e.velocityY, overshootClamping: true },
        (finished) => { if (finished) scheduleOnRN(onClose); }));
    } else {
      translateY.set(withSpring(0, { duration: 300, dampingRatio: 0.8, velocity: e.velocityY }));
    }
  }), [onClose]);

const sheetStyle = useAnimatedStyle(() => ({ transform: [{ translateY: translateY.get() }] }));
const backdropStyle = useAnimatedStyle(() => ({
  opacity: interpolate(translateY.get(), [0, HEIGHT], [1, 0], Extrapolation.CLAMP),
}));
```

Four details carry it: `onStart` captures the current value so a mid-flight grab does not teleport; projection means a short flick dismisses; the spring receives the release velocity so there is no seam; overshoot is clamped on dismissal so the sheet does not flash back. The backdrop derives from the same value and cannot drift.

For swipe-to-reveal row actions use the gesture library's swipeable row component. Let the list close the gap of a deleted row with an item layout animation (about 200ms), created once at module scope.

### Navigation choices

| Navigation | Option |
| --- | --- |
| Deeper into a hierarchy | Platform push, unmodified |
| A self-contained task the user can abandon | Modal presentation |
| A short interruption (picker, filter, share) | Form sheet with detents (design for at most three; Android caps there) |
| Between tabs | No animation |
| Reduced motion | Fade |

If you set a custom push animation, make the interactive back gesture run the same animation in reverse; otherwise swiping back looks like a different app.

### Never ship

| Never | Instead |
| --- | --- |
| `setState` in a gesture or scroll handler | Shared value and animated style |
| A call back to the React runtime per frame | `onEnd`, or a reaction at a threshold |
| Animating `height`, `width`, `margin`, `flex`, `top` | Transform and opacity |
| `entering` on rows of a virtualized list | Animate the container, or the list's item layout animation |
| A screen transition rebuilt in script | Native stack options |
| Distance-only dismissal | Velocity or distance; a flick is enough |
| A hard stop at a boundary | Rubber-band resistance |
| A haptic as the only feedback | Always paired with a visual |
| Judging feel in a dev client or simulator | Release build on the slowest supported device |

## Part 2: making mobile web feel native

Most "janky on mobile" reports are not animation problems. They are a tap delay, a highlight flash, or a hover state that will not let go. None of them reproduce in desktop device emulation.

| Symptom | Fix |
| --- | --- |
| Hover state stuck after a tap | Put hover rules inside `@media (hover: hover) and (pointer: fine)` |
| Grey or blue flash on tap | `-webkit-tap-highlight-color: transparent` on `html`, then give every tappable its own `:active` state |
| Layout taller than the screen, bottom button under the browser bar | `100dvh` for an app shell, `100svh` for a hero; plain `100vh` is the largest viewport |
| Page zooms when an input is focused (iOS) | Input `font-size` at least 16px. Never disable zoom to hide it |
| Tap feels late | `touch-action: manipulation` on controls, and feedback on `:active` or `pointerdown`, not `click` |
| Pull-to-refresh or page bounce fights the app | `overscroll-behavior: none` on `html, body`; `contain` on inner scrollers |
| Content stops short of the notch, or sits under the home indicator | `viewport-fit=cover` plus `env(safe-area-inset-*)` padding on fixed bars and sheets |
| Long-press selects a button's label | `user-select: none` on controls only, never on `body` |
| Carousel drags the page vertically | `touch-action: pan-y` on the carousel, or native scroll snap |
| Status bar colour wrong in one theme | One `theme-color` meta per `prefers-color-scheme` |

Baseline to ship before the first component:

```html
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover, interactive-widget=resizes-content">
<meta name="theme-color" media="(prefers-color-scheme: light)" content="#ffffff">
<meta name="theme-color" media="(prefers-color-scheme: dark)" content="#0a0a0a">
```

```css
html { -webkit-tap-highlight-color: transparent; -webkit-text-size-adjust: 100%; }
input, textarea, select { font-size: max(16px, 1rem); }
button, a, [role="button"] { touch-action: manipulation; }
button, [role="button"] { user-select: none; -webkit-user-select: none; }
.bottom-bar { padding-bottom: max(0.75rem, env(safe-area-inset-bottom, 0px)); }
@media (hover: hover) and (pointer: fine) { /* every :hover rule lives here */ }
```

- `interactive-widget=resizes-content` makes the software keyboard shrink the layout viewport on Android Chrome so bottom-pinned inputs follow it.
- Without `viewport-fit=cover`, every `env(safe-area-inset-*)` is 0.
- `dvh` changes as the URL bar collapses, which is right for an app shell and causes layout shift on a marketing hero; use `svh` there.
- Gate by capability, never by user agent or width. iPads have trackpads and laptops have touch screens.
- Set the right keyboard: `inputmode="numeric"` for codes, `inputmode="decimal"` for amounts, `enterkeyhint` so the return key says what it does.
- Never stop overscroll with a `touchmove` listener that calls `preventDefault`; it forces a non-passive listener and costs frames.

Verification: connect a phone, serve on the LAN address, and use Safari Web Inspector or Chrome remote debugging. Test on a phone a few years old, with the keyboard open, once in landscape, and as an installed app if that is a target. Say which fixes were confirmed on hardware and which were only read from code.
