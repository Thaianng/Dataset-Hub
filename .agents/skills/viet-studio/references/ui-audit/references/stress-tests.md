# Stress-test catalogue

## Contents
1. Method
2. Capture snippet
3. Worst-case values by kind
4. Languages and scripts
5. States
6. Environment
7. Failure signatures: what you see, cause, fix
8. Truncate, wrap or clamp
9. Error and network handling
10. Hardening snippets
11. Severity for stress findings

## 1. Method

1. Map the surface. List every value the screen renders, with source, type, limit and whether it is optional. Include the ones people forget: counts in headers, relative timestamps, badge and status text, labels that come from data, tooltips, avatars, and the length of the list itself.
2. Find real limits in the validation schema, database migration, API types and `maxlength` attributes. Note where front end and back end disagree: a 50-character input saving to a 255-character column means something longer arrives eventually through import or API. No limit anywhere is a finding.
3. Build one worst-case dataset from the tables below. Every value must be something a real user could produce or the longest value the back end accepts. `"aaaaaaaa..."` proves nothing and gets the audit dismissed. Use `example.com` or `.test` domains.
4. Spread failures across the first few rows as real data does (row 1 long name, row 2 long email, row 3 one-letter name), because those rows are what is on screen.
5. Add the cases that are not one dataset: empty, exactly one, and the realistic maximum (1,000 or more rows if the list is unpaginated).
6. Inject through the data boundary: fixture, mock, props or API stub. Never edit markup or CSS to produce a break; that tests your edit.
7. Make it switchable in development only: a `?data=worst|empty|one|many` parameter read where the fixture is chosen, or a plain segmented control fixed at the bottom of the viewport. Persist it in the URL so a reload keeps it. For a standalone component, one self-contained HTML file with both datasets inline does the job.
8. Look at each state at the component's real container width, at 320px and at the widest layout, then apply section 6.
9. Report before fixing. Keep the fixture afterwards as the regression test.

Going beyond long text matters: the breaks that ship are the short name leaving an orphaned dash, the missing avatar, "1 members", the empty list, and the translated badge.

## 2. Capture snippet

Only if the project already has Playwright; otherwise use the session's browser tool the same way. Adjust `url` and the state parameter.

```js
// capture.mjs  usage: node capture.mjs http://localhost:3000/members shots
import { chromium } from "playwright";
import { mkdirSync } from "node:fs";

const [url, out = "shots"] = process.argv.slice(2);
const widths = [320, 375, 768, 1280, 1440, 1920];
const schemes = ["light", "dark"];
const states = ["", "worst", "empty", "one"];
mkdirSync(out, { recursive: true });

const browser = await chromium.launch();
for (const colorScheme of schemes) {
  for (const width of widths) {
    const context = await browser.newContext({ viewport: { width, height: 900 }, colorScheme, reducedMotion: "reduce" });
    const page = await context.newPage();
    for (const state of states) {
      const target = state ? `${url}${url.includes("?") ? "&" : "?"}data=${state}` : url;
      await page.goto(target, { waitUntil: "networkidle" });
      await page.evaluate(() => document.fonts.ready);
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth);
      const name = `${out}/${state || "demo"}-${width}-${colorScheme}`;
      await page.screenshot({ path: `${name}.png`, fullPage: true });
      if (overflow) console.log(`horizontal overflow: ${name}`);
    }
    await context.close();
  }
}
await browser.close();
```

Useful extras with the same API: `page.emulateMedia({ forcedColors: "active" })`, a context with `locale: "de-DE"` or `"ar"`, a viewport half as wide to stand in for 200 percent zoom (640 for a 1280 desktop) plus `html { font-size: 200% }` injected with `page.addStyleTag` to test text scaling, `context.setOffline(true)`, and `page.route()` to delay or fail a request so loading and error states can be photographed.

## 3. Worst-case values by kind

### Names

| Value | What it breaks |
| --- | --- |
| `Aleksandra Wiśniewska-Kowalczyk` | Long, hyphenated, diacritics; wraps, and the hyphen is a break point |
| `Christopher Alexander Montgomery III` | Suffix; naive first-and-last initials give `CI` |
| `Jo` and `J` | Leaves a column nearly empty; one-character initials; tiny click target when the name is the link |
| `Đặng Thị Ngọc Hân` | Stacked Vietnamese diacritics clipped by tight line-height with `overflow: hidden` |
| `Nguyễn Hoàng Phương Thảo-Nguyên` | Long Vietnamese name; breaks at spaces, so it wraps to three lines in narrow columns |
| `王秀英` | No spaces; "first and last word" logic finds one word |
| `نور الهدى عبد الرحمن` | Right-to-left; punctuation and icons land on the wrong side without `dir="auto"` |
| `María José de la Cruz y Fernández` | Lowercase particles; initials and "sort by last name" |
| `Seán O'Brien-Ó Súilleabháin` | Apostrophe; escaping, search, initials |
| `dana` | All lowercase; initials should still be capitals |
| A name starting with an emoji, and one with a multi-part emoji (person plus skin tone plus profession) | `.charAt(0)` returns half a character; slicing by `.length` splits the emoji |
| `  Sam   Lee ` | Leading, trailing and repeated spaces; initials from empty words |
| Missing entirely | The UI must fall back to something (email, "Unnamed") |

### Emails, URLs, identifiers

Strings with no spaces give the browser nowhere to wrap.

| Value | What it breaks |
| --- | --- |
| `bartholomew.fitzgerald@northwind-industries-holdings.example.com` | Pushes every sibling off the row |
| `a@b.test` | A layout that assumed a long email looks empty |
| `first.last+billing-notifications@example.com` | Validation rejecting `+`; truncation hiding the meaningful part |
| `https://example.com/workspaces/acme/projects/q3-launch/docs/9f8e7d6c5b4a?tab=comments&filter=unresolved` | Overflow; end-truncation hides the part that differs |
| `9f8e7d6c-5b4a-4c3d-8e2f-1a0b9c8d7e6f` | Monospace width; candidate for middle truncation |
| `Q3 Board Deck - FINAL (revised) v12 [approved by legal].pdf` | End-truncation hides version and extension |
| `IMG_20250914_183022_HDR_portrait_edited_edited.HEIC` | Unbreakable; uppercase extension |

### Labels, titles and text from data

| Value | What it breaks |
| --- | --- |
| `Senior Product Design Engineer, Platform Infrastructure` | Three lines in a secondary slot |
| `Invitation expired 12 days ago` as a badge | Badge wraps or squeezes its neighbour |
| Twelve tags on one item; one tag named `customer-feedback-from-enterprise-onboarding` | A wall of chips; one chip wider than its container; needs a "+8" overflow |
| Empty string, whitespace only, `Untitled` | Collapsed heading, zero-height row |
| `<script>alert(1)</script>`, `&amp;`, `**bold**` | Escaping; must render as literal text |
| Text with a newline in a single-line field | Doubles the row height or is silently dropped |
| A pasted 2,000-character description | Clamping, "show more", textarea growth |

### Numbers and money

| Value | What it breaks |
| --- | --- |
| `0` | "0 members", empty progress bar, division by zero in a percentage |
| `1` | Plurals: "1 members", "1 days ago" |
| `1284` | Needs a separator: 1,284 |
| `1284000` | Width of a count badge; use compact notation (1.3M) where precision is not needed |
| `12345678.9` as currency | Overflows a totals column |
| `-42.5` | Minus sign, colour logic, accounting parentheses |
| `0.1 + 0.2` | `0.30000000000000004` shown raw |
| `142%`, `-3%` | Meters and progress bars past their bounds |
| `null`, `undefined`, `NaN` | Rendered literally |
| The same number in `de-DE` (1.284) and `en-US` (1,284), and `1.284.000 ₫` in `vi-VN` | Hard-coded separators and currency position |
| A live value going from 99 to 100 | Width jump and jitter without tabular numerals |

### Collections

| Value | What it breaks |
| --- | --- |
| 0 items | Whether an empty state exists at all |
| 1 item | Grids that look broken with one card; "1 of 1" |
| Exactly a page, and a page plus one | "Showing 40 of 40"; an empty page 2 |
| 1,000 or more, unpaginated | Scroll performance, render time, memory |
| One item ten times taller than the rest | Rows or masonry stretched to the tallest |
| Items with identical names | Lists where the name is the only distinguishing field |
| 50 options in a select, 30 tabs, 12 breadcrumb levels | Overflowing navigation with no collapse rule |

### Time

| Value | What it breaks |
| --- | --- |
| Now | "0 seconds ago" instead of "just now" |
| 12 days, 11 months, 3 years ago | Relative-time thresholds; switch to an absolute date after about a week |
| A future date | "in 3 days" rendered as "-3 days ago" |
| `1970-01-01` | A zero timestamp shown as a real date |
| `2025-12-31T23:30:00-08:00` | A different calendar day in UTC and in the user's zone |
| 1,284 hours | Durations that never roll up to days |

Use `Intl.DateTimeFormat` and `Intl.RelativeTimeFormat`, never hand-built strings.

### Images and media

| Value | What it breaks |
| --- | --- |
| An avatar URL that returns 404 | Broken-image icon instead of initials |
| No avatar | The fallback itself: size parity, colour, initials |
| A 4000 by 200 panorama, and a 200 by 4000 strip | Distortion without `object-fit: cover`; blown-out card height |
| A transparent PNG logo; a dark logo in dark mode | Invisible on its background |
| A slow image | Layout shift without reserved dimensions |
| A 12MB upload, an unsupported format | No size or type feedback |

## 4. Languages and scripts

| Case | Sample | Expect |
| --- | --- | --- |
| German compounds | `Benachrichtigungseinstellungen`, `Rechtsschutzversicherungsgesellschaften`, `Datenschutzerklärung akzeptieren` | Unbreakable long words overflow labels, buttons and table headers. Needs `overflow-wrap: anywhere` or `hyphens: auto` with `lang="de"` |
| Translation expansion | "Privacy and security" becomes `Paramètres de confidentialité et de sécurité` | Budget 30 to 40 percent extra width; short English strings can double |
| Vietnamese | `Nguyễn Thị Hồng Nhung`, `Hướng dẫn sử dụng`, `Ưu đãi đặc biệt dành riêng cho khách hàng thân thiết` | Tall stacked marks (ễ, ẫ, ặ, Ưở) clipped when line-height is under about 1.3 or a fixed height hides overflow; uppercase headings need more leading; a web font without Vietnamese glyphs falls back per character and looks patchy |
| Unbroken Vietnamese compound strings | `NguyễnThịHồngNhung`, `#KhuyếnMãiCuốiNămSiêuKhủng`, `trung-tâm-chăm-sóc-khách-hàng-toàn-quốc`, `thanhtoantructuyen.example.vn/don-hang/chi-tiet` | Hashtags, slugs and concatenated names have no spaces, so they overflow like emails. Also check that search and sort treat composed and decomposed forms of the same letter as equal (normalise to NFC) |
| Right-to-left | `dir="rtl"` with Arabic or Hebrew content | Chevrons and arrows mirror; padding and trailing actions swap sides; progress runs right to left; numbers and Latin fragments stay left-to-right. Physical properties (`margin-left`, `left`) are the usual cause; flag them only where the rendering is actually wrong, since `left: 50%` with `translateX(-50%)` is direction-neutral |
| Chinese, Japanese, Korean | `王秀英`, a paragraph with no spaces | Breaks anywhere, which is correct; check line-height, font fallback, and that "word count" or initials logic does not assume spaces |
| Thai, Hindi | Any sentence | Tall marks above and below the line; no spaces between Thai words |
| Mixed direction | An Arabic name followed by a Latin email and a number | Punctuation jumps around without `dir="auto"` or `<bdi>` |
| Locale formats | Dates, decimals, currency, first day of week | Anything not coming from `Intl` |
| Input methods | Typing Vietnamese with Telex or VNI, or Japanese, into a chat or search box | Enter must not submit while composing; live validation must not reject the intermediate text |

Quick layout-only check without translations: pseudo-localise by lengthening every string about 35 percent and adding accents (`Save` becomes `[Šàvéé ~~]`). Hard-coded and concatenated strings stay unchanged and reveal themselves.

## 5. States

| State | What to look for |
| --- | --- |
| Loading, first load | A skeleton matching the final layout so nothing shifts; no spinner flash for sub-300ms work |
| Loading, slow (throttle to slow 3G, 4x CPU) | Is anything shown within a second; can the user still navigate away; is the button protected from double submission |
| Loading more, refresh | Existing content stays visible; position is kept |
| Empty, first use | Says what will appear here and offers the first action |
| Empty, no results | Different from first use: names the query or filters and offers to clear them |
| Partial | Some optional fields missing in some rows; rows still align; no orphaned dashes or empty lines |
| Error, request failed | A human message, a retry, input preserved; never a raw exception or an endless spinner |
| Error by status | 401 goes to sign-in and returns; 403 explains permission; 404 offers a way back; 429 says when to retry; 500 apologises and offers retry |
| Offline | Detected and stated; queued or blocked actions are clear |
| Validation | Errors next to fields; first invalid field focused; nothing wiped |
| Success | The visible result; a message only when the effect is elsewhere |
| Permission-limited | Read-only users see the same layout, with disabled actions explained or removed consistently |
| Every enum value at once | All statuses in one list; badge widths vary; colour meanings hold |
| The current user in the list | "You" label; self-destructive actions removed |
| Stale or concurrent | Edited elsewhere, deleted elsewhere, optimistic update rolled back |
| Interrupted | Back button mid-flow, reload mid-form, session expiry while typing, a second tab |
| Long session | A dashboard left open for a day: stale timestamps, growing memory, expired token on the next click |

## 6. Environment

Flip to the worst-case data first, then change these.

| Condition | What it breaks |
| --- | --- |
| Container at 320px | Every overflow above, at once |
| The component placed in a narrow sidebar (280px) | Designs that assumed the full page |
| 2560px wide | Unbounded line length; content stranded on one side |
| Browser zoom 200 percent, or root font size raised to 32px | Fixed heights clip growing text; `px` type ignores the setting |
| Short viewport (landscape phone, 360px tall) | Sticky header and footer leave no room; modals taller than the screen with no scroll |
| Software keyboard open | Bottom-pinned inputs hidden; `100vh` layouts jump |
| Dark mode | Hard-coded colours, invisible borders and logos, shadows that vanish |
| `dir="rtl"` | Icons, chevrons, padding, order of trailing actions |
| Touch | Hover-only actions unreachable; targets too small or too close |
| Keyboard only | See the keyboard walk in `accessibility.md` |
| Reduced motion | State changes that only an animation communicated |
| Forced colours (Windows high contrast) | Borders and focus drawn only with `box-shadow` or background disappear |
| Slow network with a cold cache | Font swap shifts, image pop-in, late-arriving banners pushing content |
| Script fails or is blocked | Content hidden at `opacity: 0` waiting for a reveal that never runs |
| Print, if anyone will print it | Navigation and backgrounds on paper; cut-off tables |

## 7. Failure signatures

| What you see | Cause | Fix |
| --- | --- | --- |
| Avatar or icon squashed into an oval | Flex child shrinking | `flex-shrink: 0` on fixed-size boxes |
| Text overflows its box instead of wrapping or truncating | Flex or grid child has `min-width: auto` | `min-width: 0` on the text column; `minmax(0, 1fr)` in grid |
| Email, URL or hashtag runs past the edge | No break opportunity | `overflow-wrap: anywhere` on that element |
| Trailing menu or button pushed off screen | Middle content took all the room | `min-width: 0` on the middle, `flex-shrink: 0` on the action |
| Badge wraps to two lines | Badge allowed to shrink | `white-space: nowrap; flex-shrink: 0`, and decide what yields instead |
| Avatar floating beside a three-line name | `align-items: center` on rows of varying height | Top-align once text can wrap |
| Last row cut through mid-glyph | Fixed-height container, no scroll cue | Intended `overflow` with a visible scrollbar or fade |
| A normal word broken mid-word in a heading | `word-break: break-all` | `overflow-wrap: anywhere`, which breaks only when it must |
| Wrong initials or a replacement character | `name.split(" ")[0][0]` | Graphemes via `Intl.Segmenter`; first and last word, skipping suffixes; icon fallback |
| An orphaned dash or blank line | Placeholder rendered for a missing optional field | Omit the line, or reserve its height on purpose |
| "1 members", "0 member" | Hard-coded plural | `Intl.PluralRules`, or separate strings per category |
| Numbers jitter as they update; columns do not line up | Proportional figures | `font-variant-numeric: tabular-nums` |
| `1284`, `NaN`, `undefined`, a 17-digit decimal | Raw value rendered | `Intl.NumberFormat`; guard null |
| Translated button label overflows | Fixed-width button | Width from content with padding and `min-width` |
| Diacritics clipped at the top or bottom | Tight line-height with `overflow: hidden`, or a fixed height | Looser line-height; `min-height` instead of `height` |
| Broken-image icon | No error fallback | Fall back to initials; `object-fit: cover` |
| Truncated text with no way to read the rest | `text-overflow: ellipsis` alone | `title` or tooltip, and the full value available elsewhere |
| Page scrolls sideways | `100vw`, a fixed width, a wide table or `pre` | `width: 100%`; `max-width: 100%`; wrap the table in an `overflow-x: auto` container |
| Layout jumps when data arrives | No reserved space | `width` and `height` or `aspect-ratio` on media; skeletons matching the final layout; `min-height` on async regions |
| Sticky header covers the focused field or the anchor target | No scroll offset | `scroll-padding-top` on the scroller |
| Modal taller than the viewport, buttons unreachable | Fixed height, no inner scroll | `max-height: min(80dvh, 40rem)`, scroll the body, keep actions visible |
| Raw `<b>` or `&amp;` in text | Escaped at the wrong layer | Escape once at render; never inject user HTML |
| 1,000 rows stutter | Everything rendered | Paginate or virtualise, and say which |
| Element invisible in dark mode | Hard-coded colour | The token |
| Arrow points the wrong way in RTL | Physical asset or property | Logical properties; mirror directional icons |

## 8. Truncate, wrap or clamp

Decide per field, not globally.

- Wrap what the user needs in full to identify something: names, titles in a detail view. Two lines is fine; four means the column is too narrow.
- Truncate at the end for secondary text where the start carries the meaning: role, description, message preview. Always pair it with a way to read the whole value.
- Truncate in the middle when items differ at the end: file names, long emails on one domain, paths, hashes.
- Clamp multi-line previews in cards (`-webkit-line-clamp` with `display: -webkit-box; -webkit-box-orient: vertical; overflow: hidden`) so card heights stay predictable.
- Never truncate numbers, amounts, dates, headings, error messages, button labels or anything the user compares.

These are decisions for the report's "decisions for the user" section, with a recommendation.

## 9. Error and network handling

- Every request has a visible pending state, a failure state and a retry. An endless spinner is the most common shipped defect.
- Error text: what failed, why if known, what to do. Offer the action as a button, not as prose.
- Preserve input on every failure; never clear a form because the server said no.
- Prevent double submission by disabling the control while its own request is in flight, and make the operation idempotent where possible.
- Optimistic updates roll back visibly on failure and offer retry.
- Reversible actions run at once with Undo for 5 to 10 seconds; irreversible ones confirm, naming the object.
- Custom drag and slider surfaces clear their dragging state on `pointercancel`, lost pointer capture and window blur, so the next touch works without a reload.
- Time out long waits and say so; do not leave the user guessing whether to wait.

## 10. Hardening snippets

```css
/* a row that survives long content */
.row { display: flex; align-items: flex-start; gap: 12px; }
.row-avatar, .row-actions { flex-shrink: 0; }
.row-text { min-width: 0; }
.row-email { overflow-wrap: anywhere; }

/* one-line truncation */
.truncate { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

/* grid tracks that can shrink */
.grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(16rem, 100%), 1fr)); }
.split { display: grid; grid-template-columns: minmax(0, 2fr) minmax(0, 1fr); }

/* headings that wrap sanely in any language */
h1, h2, h3 { overflow-wrap: break-word; min-width: 0; text-wrap: balance; }
:lang(de) p { hyphens: auto; }

/* direction-neutral spacing */
.item { margin-inline-start: 1rem; padding-inline: 1rem; border-inline-end: 1px solid; text-align: start; }
[dir="rtl"] .icon-directional { transform: scaleX(-1); }

/* media that cannot shift or distort */
img, video { max-width: 100%; height: auto; }
.avatar { width: 40px; height: 40px; object-fit: cover; border-radius: 50%; }
```

```js
// plurals and numbers without a library
const plural = new Intl.PluralRules("en");
const members = (n) => `${new Intl.NumberFormat("en").format(n)} ${plural.select(n) === "one" ? "member" : "members"}`;

// compact counts and relative time
new Intl.NumberFormat("en", { notation: "compact", maximumFractionDigits: 1 }).format(1284000); // "1.3M"
new Intl.RelativeTimeFormat("vi", { numeric: "auto" }).format(-1, "day");                       // "Hôm qua"

// initials that survive emoji, suffixes and odd spacing
function initials(name, locale = "en") {
  const words = name.trim().split(/\s+/).filter((w) => !/^(jr|sr|ii|iii|iv)\.?$/i.test(w));
  if (!words[0]) return "";
  const first = (w) => [...new Intl.Segmenter(locale, { granularity: "grapheme" }).segment(w)][0].segment;
  const picks = words.length > 1 ? [words[0], words[words.length - 1]] : [words[0]];
  return picks.map(first).join("").toLocaleUpperCase(locale);
}

// Enter that respects input methods
input.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.isComposing && e.keyCode !== 229) submit();
});
```

## 11. Severity for stress findings

| Level | Meaning | Maps to |
| --- | --- | --- |
| Broken | Content unreadable, action unreachable, or wrong data shown | P0 or P1 |
| Ugly | Readable but visibly wrong: squashed avatar, wrapped badge, clipped accent | P2 |
| Fragile | Fine today, one realistic step from breaking: no limit, no fallback, no error state | P2, or P1 if the step is likely |

A short report on a sturdy component is a good result. List what held up.
