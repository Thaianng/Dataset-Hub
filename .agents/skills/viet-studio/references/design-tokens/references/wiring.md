# Wiring tokens into a project

Read this when connecting the token file to plain CSS, Tailwind, a component library, React Native, or anything that needs the values outside CSS. The rule in every case: one source of truth, and everything else points at it or is generated from it.

## Contents

1. Plain CSS
2. Loading fonts
3. Tailwind v4
4. Tailwind v3
5. Component libraries with their own variable names
6. JavaScript, canvas and SVG
7. React Native and Expo
8. Exporting

## 1. Plain CSS

```html
<link rel="stylesheet" href="/styles/tokens.css">
<link rel="stylesheet" href="/styles/themes/fjord.css">   <!-- optional, after the base -->
<link rel="stylesheet" href="/styles/app.css">
```

Order is the whole mechanism: base tokens, then a theme, then everything that uses them. In a bundled project the same order goes into one entry file:

```css
@import "./tokens.css";
@import "./themes/fjord.css";
@import "./app.css";
```

Use the tokens directly in components:

```css
.card {
  background: var(--card-bg);
  border: 1px solid var(--card-border);
  border-radius: var(--card-radius);
  padding: var(--card-pad);
}
.card h3 { font-size: var(--text-xl); margin: 0 0 var(--space-2); }
.card p  { color: var(--ink-2); margin: 0; }
```

Notes:

- A local override scopes to a subtree: `.sidebar { --surface: var(--sunken); }`. Everything inside follows, because custom properties inherit.
- A fallback (`var(--x, 12px)`) hides a missing token. Use one only where the stylesheet must work without the token file, such as an embeddable widget.
- Custom properties are resolved where they are used, so a theme that changes `--accent` also changes `--button-bg: var(--accent)` without restating it.
- A CSS Module, a styled component or a Vue scoped style reads the same variables. Do not mirror the token values into a JavaScript theme object for those; that is a second source.

## 2. Loading fonts

Each theme names its stylesheet in a `Load:` comment. Put it in the document head, before the CSS that uses it:

```html
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Commissioner:wght@400;500;600&display=swap&subset=vietnamese">
```

- Request only the weights the tokens use. Three weights of one family is typical; a variable font is one file for all of them.
- `display=swap` shows the fallback at once and swaps when the font arrives. The fallback stack in the token decides how much the page shifts, so it must be the same kind of face.
- For production, self-hosting removes a third-party request: download the WOFF2 files, declare them with `@font-face` (one block per weight, `font-display: swap`, and `unicode-range` if you split Latin from Vietnamese), and preload only the one face used in the first screen.
- Before relying on a face for Vietnamese, look at its specimen with real text. A family listed with the subset can still have clumsy stacked marks at heading sizes.

## 3. Tailwind v4

Tailwind v4 is configured in CSS. Keep the colours as ordinary custom properties (so the dark block and themes keep working) and map them into Tailwind's namespaces with `@theme inline`, which makes each utility emit `var(--bg)` rather than a copied value.

```css
@import "tailwindcss";
@import "./tokens.css";

/* dark: variants follow the same attribute the tokens use (rarely needed, see below) */
@custom-variant dark (&:where([data-theme="dark"], [data-theme="dark"] *));

@theme inline {
  /* colours: drop the stock palette, expose the roles */
  --color-*: initial;
  --color-bg: var(--bg);
  --color-surface: var(--surface);
  --color-sunken: var(--sunken);
  --color-ink: var(--ink);
  --color-ink-2: var(--ink-2);
  --color-ink-3: var(--ink-3);
  --color-line: var(--line);
  --color-line-strong: var(--line-strong);
  --color-accent: var(--accent);
  --color-accent-hover: var(--accent-hover);
  --color-accent-ink: var(--accent-ink);
  --color-accent-soft: var(--accent-soft);
  --color-link: var(--link);
  --color-focus: var(--focus);
  --color-ok: var(--ok);
  --color-ok-soft: var(--ok-soft);
  --color-warn: var(--warn);
  --color-warn-soft: var(--warn-soft);
  --color-err: var(--err);
  --color-err-soft: var(--err-soft);

  /* type */
  --font-*: initial;
  --font-display: var(--font-display);
  --font-body: var(--font-body);
  --font-mono: var(--font-mono);
  --default-font-family: var(--font-body);
  --default-mono-font-family: var(--font-mono);

  --text-*: initial;
  --text-xs: var(--text-xs);
  --text-sm: var(--text-sm);
  --text-md: var(--text-md);
  --text-lg: var(--text-lg);
  --text-xl: var(--text-xl);
  --text-2xl: var(--text-2xl);
  --text-3xl: var(--text-3xl);

  --leading-*: initial;
  --leading-tight: var(--leading-tight);
  --leading-snug: var(--leading-snug);
  --leading-body: var(--leading-body);

  /* shape, elevation, motion */
  --radius-*: initial;
  --radius-s: var(--radius-s);
  --radius-m: var(--radius-m);
  --radius-l: var(--radius-l);

  --shadow-*: initial;
  --shadow-1: var(--shadow-1);
  --shadow-2: var(--shadow-2);
  --shadow-3: var(--shadow-3);

  --ease-*: initial;
  --ease-out: var(--ease);
  --ease-in: var(--ease-in);
  --ease-in-out: var(--ease-in-out);
  --default-transition-duration: var(--dur);
  --default-transition-timing-function: var(--ease);

  /* named sizes beside the numeric spacing scale */
  --spacing-gutter: var(--gutter);
  --spacing-section: var(--space-9);
  --spacing-control: var(--control);
  --container-page: var(--container);
  --container-measure: var(--measure);
}
```

That yields `bg-bg`, `bg-surface`, `text-ink`, `text-ink-3`, `border-line`, `bg-accent text-accent-ink hover:bg-accent-hover`, `ring-focus`, `font-display`, `text-xl`, `leading-tight`, `rounded-m`, `shadow-2`, `px-gutter`, `py-section`, `min-h-control`, `max-w-page`, `max-w-measure`. Opacity modifiers such as `bg-accent/50` work, because v4 builds them with `color-mix()`.

Things to know:

- `--color-*: initial` (and the other `initial` lines) removes Tailwind's defaults for that namespace, so `bg-indigo-500`, `rounded-lg` and `shadow-md` stop existing and cannot drift back in. Leave a line out to keep the stock values for that namespace.
- Several names in this kit's contract are also Tailwind theme variables: `--text-xs` to `--text-3xl`, `--font-sans`, `--font-mono`, `--leading-tight`, `--leading-snug`, `--ease-in`, `--ease-in-out`. The token file is unlayered, so its values win over Tailwind's and the same-named utilities quietly take them. The mapping above makes that explicit and also removes Tailwind's paired line-heights for the type sizes. Without the mapping, expect `text-xl` to be 24px, not Tailwind's 20px.
- Spacing is the one scale that does not line up. Tailwind's numeric utilities multiply a 4px base: `p-4` is 16px but `p-5` is 20px, while `--space-5` is 24px. In a Tailwind project, use Tailwind's multipliers as the spacing scale and allow only the ones that equal a token step:

  | Token | `--space-1` | `-2` | `-3` | `-4` | `-5` | `-6` | `-7` | `-8` |
  | --- | --- | --- | --- | --- | --- | --- | --- | --- |
  | Tailwind number | 1 | 2 | 3 | 4 | 6 | 8 | 12 | 18 |
  | Pixels | 4 | 8 | 12 | 16 | 24 | 32 | 48 | 72 |

  A quick check for multipliers outside the set: `grep -rnoE '\b(p|m|gap|space)[xytrbl]?-(5|7|9|10|11|14|16|20)\b' src`.
- Because the semantic colours flip by themselves, a correctly wired project needs almost no `dark:` classes. A component full of `bg-white dark:bg-zinc-900 text-zinc-900 dark:text-zinc-100` is the symptom of colours that are not semantic; replace each pair with one role (`bg-surface text-ink`).
- Arbitrary values (`p-[13px]`, `text-[#123456]`, `bg-[var(--neutral-700)]`) bypass the theme. `scripts/find-drift.mjs` counts them.
- Reusable recipes belong in components (a `Button` component, or a class in `@layer components`), not in long class strings repeated across files.

This mapping was compiled against Tailwind 4.3. Minor versions have moved namespace names before, so if a utility is missing, check the installed version's default `theme.css` for the namespace it expects.

## 4. Tailwind v3

Version 3 is configured in JavaScript. Replace the stock scales rather than extending them, so the defaults are not available to drift toward.

```js
// tailwind.config.js
module.exports = {
  darkMode: ['selector', '[data-theme="dark"]'],   // v3.4.1 and later; earlier versions use ['class', '[data-theme="dark"]']
  content: ['./src/**/*.{html,js,jsx,ts,tsx,vue,svelte}'],
  theme: {
    colors: {
      transparent: 'transparent',
      current: 'currentColor',
      bg: 'var(--bg)', surface: 'var(--surface)', sunken: 'var(--sunken)',
      ink: { DEFAULT: 'var(--ink)', 2: 'var(--ink-2)', 3: 'var(--ink-3)' },
      line: { DEFAULT: 'var(--line)', strong: 'var(--line-strong)' },
      accent: { DEFAULT: 'var(--accent)', hover: 'var(--accent-hover)', ink: 'var(--accent-ink)', soft: 'var(--accent-soft)' },
      link: 'var(--link)', focus: 'var(--focus)',
      ok: { DEFAULT: 'var(--ok)', soft: 'var(--ok-soft)' },
      warn: { DEFAULT: 'var(--warn)', soft: 'var(--warn-soft)' },
      err: { DEFAULT: 'var(--err)', soft: 'var(--err-soft)' },
    },
    fontFamily: { display: 'var(--font-display)', body: 'var(--font-body)', mono: 'var(--font-mono)' },
    fontSize: {
      xs: 'var(--text-xs)', sm: 'var(--text-sm)', md: 'var(--text-md)', lg: 'var(--text-lg)',
      xl: 'var(--text-xl)', '2xl': 'var(--text-2xl)', '3xl': 'var(--text-3xl)',
    },
    lineHeight: { tight: 'var(--leading-tight)', snug: 'var(--leading-snug)', body: 'var(--leading-body)' },
    borderRadius: { none: '0', s: 'var(--radius-s)', m: 'var(--radius-m)', l: 'var(--radius-l)', full: '9999px' },
    boxShadow: { none: 'none', 1: 'var(--shadow-1)', 2: 'var(--shadow-2)', 3: 'var(--shadow-3)' },
    extend: {
      spacing: { gutter: 'var(--gutter)', section: 'var(--space-9)', control: 'var(--control)' },
      maxWidth: { page: 'var(--container)', measure: 'var(--measure)' },
      transitionDuration: { DEFAULT: 'var(--dur)', fast: 'var(--dur-fast)', slow: 'var(--dur-slow)' },
      transitionTimingFunction: { DEFAULT: 'var(--ease)', in: 'var(--ease-in)', 'in-out': 'var(--ease-in-out)' },
    },
  },
};
```

In v3 an opacity modifier (`bg-accent/50`) does not work on a colour given as a bare `var()`. If the project needs modifiers, store the channels in a second variable and use the `<alpha-value>` placeholder: `accent: 'oklch(var(--accent-lch) / <alpha-value>)'` with `--accent-lch: 45% 0.076 215`. Prefer a named soft token over a modifier where the tint carries text, since a modifier has no checked contrast. The spacing note from the v4 section applies unchanged.

## 5. Component libraries with their own variable names

When a project uses a library that ships its own variable contract (shadcn/ui is the common case), that contract is the existing system: keep its names and give them values built with this skill's method. Do not load a second set of names beside it.

| Library variable | Role in this skill's terms | Note |
| --- | --- | --- |
| `--background` / `--foreground` | `--bg` / `--ink` | |
| `--card`, `--popover` (+ `-foreground`) | `--surface` / `--ink` | in dark mode make popover one step lighter than card |
| `--primary` / `--primary-foreground` | `--accent` / `--accent-ink` | |
| `--secondary` / `--secondary-foreground` | `--sunken` / `--ink` | the quiet button |
| `--muted` / `--muted-foreground` | `--sunken` / `--ink-3` | check 4.5:1 for the foreground on both `--background` and `--muted` |
| `--accent` / `--accent-foreground` | `--accent-soft` / `--ink` | here "accent" means the hover and selected tint, not the brand colour |
| `--destructive` | `--err` | |
| `--border` | `--line` | |
| `--input` | `--line-strong` | the default is often too faint to pass 3:1 |
| `--ring` | `--focus` | |
| `--radius` | `--radius-m` | the library derives smaller radii from it |

The `--accent` clash is the trap: the same word means the brand action colour here and a faint hover tint there. In such a project, follow the library's meaning everywhere and call the brand colour `--primary`.

To check contrast with `scripts/contrast.mjs` on a file that uses other names, either run single pairs (`--pair "<foreground>" "<background>"`) or edit the `PAIRS` list at the top of the script to the library's names; it is a plain array.

## 6. JavaScript, canvas and SVG

```js
// read a token (for canvas, charts, a map style)
const css = getComputedStyle(document.documentElement);
const accent = css.getPropertyValue('--accent').trim();

// re-read when the mode changes
matchMedia('(prefers-color-scheme: dark)').addEventListener('change', redraw);
new MutationObserver(redraw).observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
```

- A canvas does not repaint when a custom property changes, so anything drawn from tokens needs the two listeners above.
- `getPropertyValue` returns the declared text of a custom property, which may be `oklch(...)`. Canvas accepts that in current browsers; a charting library that parses colours itself may not, so convert through a temporary element (`el.style.color = value; getComputedStyle(el).color`).
- Inline SVG reads tokens directly: `fill="currentColor"` for icons so they follow the text colour, `stroke="var(--line)"` for rules, `style="fill: var(--accent)"` for marks. An SVG loaded through `<img>` cannot see the page's custom properties; inline it or ship a version per mode.
- Chart series colours are their own small set (`--data-1` to `--data-6`), chosen to differ in lightness as well as hue so they survive greyscale and colour-blind viewing. Do not reuse `--ok` and `--err` as series colours unless the series mean success and failure.

## 7. React Native and Expo

There are no custom properties in React Native, so the token file becomes a typed object with the same role names, and the mode comes from the system hook.

```ts
// theme.ts
export const space = { 1: 4, 2: 8, 3: 12, 4: 16, 5: 24, 6: 32, 7: 48, 8: 72 } as const;
export const radius = { s: 4, m: 8, l: 14, full: 999 } as const;
export const text = { xs: 12, sm: 14, md: 16, lg: 19, xl: 24, xxl: 32, display: 40 } as const;

const light = {
  bg: '#f3f6f8', surface: '#fcfdfe', sunken: '#e8edf0',
  ink: '#14181d', ink2: '#3f4750', ink3: '#59626c',
  line: '#d5dbe0', lineStrong: '#78828c',
  accent: '#0f5f73', accentInk: '#fcfdfe', accentSoft: '#d9edf3',
  ok: '#1a6b3a', warn: '#7a4d00', err: '#ad1f1f',
};
const dark: typeof light = {
  bg: '#0f1318', surface: '#161b21', sunken: '#0a0d11',
  ink: '#e6eaee', ink2: '#b4bcc4', ink3: '#939ca6',
  line: '#272e36', lineStrong: '#78828c',
  accent: '#67b6cb', accentInk: '#0a0d11', accentSoft: '#12343e',
  ok: '#7fd39a', warn: '#e9bd62', err: '#f58a80',
};
export const themes = { light, dark };
export type Theme = typeof light;
```

```tsx
import { useColorScheme } from 'react-native';
import { themes, space, radius } from './theme';

export function useTheme() { return themes[useColorScheme() === 'dark' ? 'dark' : 'light']; }

function Card({ children }: { children: React.ReactNode }) {
  const t = useTheme();
  return <View style={{ backgroundColor: t.surface, borderColor: t.line, borderWidth: 1, borderRadius: radius.m, padding: space[5] }}>{children}</View>;
}
```

- Values are hex, because `oklch()` is not parsed by React Native's style system. Compute them once (`contrast.mjs --pair` prints the hex of any OKLCH colour) and check the pairs with the same script. The hex values above are placeholders for the shape; replace them with the project's own.
- Numbers are density-independent points, not pixels, and there is no rem. Respect the user's text size by leaving `allowFontScaling` on and testing at the largest setting.
- If the project already uses a styling library with its own theme (NativeWind, Tamagui, Restyle, Unistyles), put the same roles into that library's theme format instead of adding a parallel object.
- Shadows are per platform: `boxShadow` where the React Native version supports it, otherwise `elevation` on Android and the `shadow*` properties on iOS. Define the three levels once as style objects and reuse them.

## 8. Exporting

Other tools (a design file, a native app, documentation) should receive generated output, never a hand-kept copy.

```js
// export-tokens.mjs: node export-tokens.mjs tokens.css > tokens.json   (light values, flat)
import { readFileSync } from 'node:fs';
const css = readFileSync(process.argv[2], 'utf8').replace(/\/\*[\s\S]*?\*\//g, '');
const out = {};
for (const block of css.match(/^:root\s*\{[\s\S]*?\}/gm) ?? [])
  for (const m of block.matchAll(/(--[\w-]+)\s*:\s*([^;]+);/g)) out[m[1].slice(2)] = m[2].trim();
console.log(JSON.stringify(out, null, 2));
```

- The output keeps references as written (`"ink": "var(--neutral-900)"`), which preserves the layering. A consumer that needs final values should resolve them in a browser with `getComputedStyle`, where `clamp()` and `var()` are actually evaluated.
- If a tool expects the Design Tokens Community Group format, wrap each entry as `{ "$value": ..., "$type": "color" | "dimension" | "fontFamily" | "duration" | "cubicBezier" }` and nest by group. Treat that file as a build product and regenerate it whenever the CSS changes.
- For email or a PDF renderer, export hex: resolve each colour once and write a small static block. Those targets cannot read custom properties reliably.
