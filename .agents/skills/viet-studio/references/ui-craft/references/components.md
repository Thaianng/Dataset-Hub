# Component detail

The parts people touch. A page can have a good idea and still read as unfinished because an input is two pixels shorter than the button beside it, a focus ring fades in, or the empty state says "No data". These are the details that separate built from assembled.

Animation of these components (durations, easing, enter and exit) belongs to `motion-craft`. Component code structure in React belongs to `react-patterns`.

## Contents

1. The states every control has
2. Buttons
3. Links
4. Form fields
5. Forms as a whole
6. Selection controls
7. Cards
8. Tables and lists
9. Navigation
10. Footers
11. Dialogs, popovers, menus, tooltips
12. Feedback: loading, empty, error, success
13. Pricing, testimonials, statistics
14. Browser surfaces
15. Which library for which job

## 1. The states every control has

| State | Trigger | Treatment |
| --- | --- | --- |
| Default | at rest | the base style |
| Hover | pointer over, inside `@media (hover: hover)` | one signal: a step of colour, or a 1px lift. Not both, never a new hue |
| Focus-visible | keyboard focus | a 2px outline in the focus colour, offset 2px, at 3:1 against its surroundings, appearing instantly |
| Active | during the press | a step darker or a 1px drop; this is what makes a control feel responsive |
| Disabled | not available | three channels together: reduced opacity (about 0.55), `cursor: not-allowed`, and the `disabled` attribute (or `aria-disabled` if it must stay focusable to explain itself) |
| Loading | waiting on a request | progress inside the control; the label stays readable and the width does not change |
| Error | failed | error colour on the border, a message, `aria-invalid`; never colour alone |
| Success | done | the result itself; a brief check at most |

A control missing one of the first five is unfinished. Hover effects on things that are not interactive are a fault, and so is a hover that only exists for mouse users when it reveals something essential.

```css
:focus-visible { outline: 2px solid var(--focus); outline-offset: 2px; }
input:focus-visible, textarea:focus-visible, select:focus-visible { outline-offset: -1px; } /* inset, so rings never collide */
```

## 2. Buttons

- **One filled primary per view.** It is the action the page exists for. Everything else is outlined, tonal or plain text and visibly quieter. Two filled buttons side by side means the hierarchy has not been decided. A dialog counts as its own view.
- **Two button sizes at most**, at least 6px apart in height. Marketing pages: 44 to 52px. Product UI: 32 to 40px, with the hit area extended to 44px.
- **Height matches the field beside it** exactly.
- **Padding:** horizontal about twice the vertical; 16 to 24px at the sides. A button with an icon pads the icon side slightly less.
- **Label:** a verb and, where it helps, an object ("Save changes", "Book a table"). Sentence case. Never wraps: `white-space: nowrap`, and shorten the text before anything else.
- **Radius** follows the system: the same family as inputs. Pills are a choice for the whole control set, not for one button.
- **Destructive** actions use a quiet style at rest and turn red only in the confirmation, unless deleting is the screen's one job.
- **Loading:** disable to prevent a double submit, keep the label, add a small spinner beside it, and keep the width fixed.
- **Icon-only buttons** need `aria-label`, a tooltip, and a 44px hit area even if the glyph is 20px:

```css
.icon-btn { position: relative; }
.icon-btn::before { content: ""; position: absolute; inset: -10px; } /* extends the hit area, not the look */
```

- Always set `type="button"` or `type="submit"` explicitly; the default submits forms by accident.
- Avoid: gradient fills, shadows on every button, a ghost button that looks like plain text next to plain text links, an arrow on every label, slanted or skewed shapes.

## 3. Links

- In running text: underlined, in the link colour, with `text-underline-offset` around 0.15 to 0.2em. Colour alone fails for anyone who cannot see the difference.
- Hover: thicker underline or a colour step. Visited state only on content sites where it helps (docs, search results).
- Navigation links: no underline at rest; the current page marked with `aria-current="page"` and a visible, non-colour cue (weight, a bar, a ground).
- The words of a link say where it goes. "Click here" and "Learn more" mean nothing out of context.
- Links navigate, buttons act. A `div` with a click handler is neither.
- External links say so in words or with an icon only when it matters to the reader.

## 4. Form fields

**Anatomy, top to bottom:** a visible label; the field; one helper line that is replaced by the error when there is one.

- **Label** above the field, 4 to 8px away, always visible. A placeholder is never the label: it disappears on typing and fails contrast.
- **Placeholder** shows a format ("name@example.com", "01 Jan 2026") or nothing. Never an instruction.
- **Field:** a 1px border in the strong line colour (it needs 3:1 against the ground, which a hairline does not have), the surface colour inside, 16px text (smaller text makes iOS zoom the page), horizontal padding of 12 to 16px.
- **The border never changes width between states.** State moves through `border-color`, `background-color`, `outline` or `box-shadow`. A border that thickens on focus shifts the layout by a pixel.
- **Helper line** reserves its height (`min-height: 1lh`) so the form does not jump when an error appears.
- **Right-edge slot** of about 24px reserved for a clear button, an error icon or a spinner.
- **Height** equals the button's. Vertical padding is (height minus line-height) divided by two.

```css
.field { display: grid; gap: var(--space-2); }
.field label { font-size: var(--text-sm); font-weight: 600; }
.field input {
  min-height: var(--control); padding-inline: var(--space-3);
  font: inherit; color: var(--ink); background: var(--surface);
  border: 1px solid var(--line-strong); border-radius: var(--radius-s);
}
.field input:hover { border-color: var(--ink-2); }
.field input[aria-invalid="true"] { border-color: var(--err); }
.field .help { min-height: 1lh; font-size: var(--text-sm); color: var(--ink-3); }
.field .help[data-error] { color: var(--err); }
.field input:disabled { opacity: 0.55; cursor: not-allowed; }
```

**Attributes that make a field work:** `name`, the right `type` (`email`, `tel`, `url`, `number`, `search`, `date`), `inputmode` for the right phone keyboard, `autocomplete` with the standard token (`email`, `given-name`, `street-address`, `one-time-code`, `current-password`, `new-password`), `required` plus a visible word, `spellcheck="false"` on codes and emails. Never block paste, especially on passwords and verification codes.

**Other controls.**

- Textarea: `resize: vertical`, a minimum of three or four lines.
- Select: the native element with a custom chevron; build a custom one only on top of a library that keeps keyboard and screen reader behaviour.
- A one-field form (subscribe, search) is about 20rem wide with the button beside it at the same height; do not weld the input and button into one bordered shape unless the whole control set works that way.

## 5. Forms as a whole

- **One column.** Side-by-side fields only for things read as one (city and postcode, first and last name). People complete single-column forms faster and miss fewer fields.
- **Group** related fields with a heading and space; long forms become steps with a visible position ("Step 2 of 4").
- **Width of a field hints at the answer's length:** a postcode field is short, an address field long.
- **Mark the minority.** If most fields are required, mark the optional ones with the word "optional", and the reverse.
- **Validate on blur** once a field has been touched, then on each keystroke while it is in error so the message clears as soon as it is fixed. Never show an error before the user has typed.
- **Error messages** sit under their field, say what is wrong and how to fix it in one sentence ("Enter a date after today"), and are tied to the field with `aria-describedby`. On submit, focus the first invalid field and, for long forms, summarise the errors at the top with links.
- **Submit stays enabled** until a request starts. A permanently disabled button with no explanation is a dead end; if it must be disabled, say why beside it.
- **Keep what was typed** after an error, a reload or a back navigation.
- **Do not ask twice** for something already given in the same flow.
- **A form that is not connected yet says so.** It never prints "Thanks, we'll be in touch" with no request behind it.
- **Destructive or irreversible** submissions state the consequence on the button ("Delete 3 files").

## 6. Selection controls

| Choice | Control |
| --- | --- |
| One of two to five, all visible | Radio group or segmented control |
| One of many | Select, or a combobox with search past about 15 options |
| Several of a few | Checkboxes |
| On or off, applied immediately | Switch |
| On or off, applied on save | Checkbox |
| A value in a range where precision is loose | Slider with the value shown |

- Use native inputs and theme them with `accent-color`; the whole row including the label is clickable.
- Checkbox and radio hit areas are the 44px row, not the 16px box.
- A segmented control shows every option at once; if the labels do not fit on a phone, it is a select.
- Tabs switch views of the same thing and keep state in the URL; they do not wrap, they scroll sideways.
- A switch takes effect at once. If there is a Save button, it should be a checkbox.

## 7. Cards

A card is a container for one independent thing: an item in a collection, a clickable summary, a widget. It is not the default wrapper for content.

- **Earn it.** Use a card when the content is of a different kind from its surroundings, is independently interactive, or repeats as a set. Otherwise use space, a rule or a band.
- **One surface treatment:** a border, or a shadow, or a tinted ground. Not two.
- **Never nested.** No card in a card, no bordered box inside a card.
- **A clickable card is one link:** the whole surface is the target (stretch the title's link over it), with one hover signal on the container, a visible focus ring around the card, and no second-level buttons competing inside unless they are clearly separate.
- **Inside:** padding of 24 to 40px on marketing pages and 12 to 20px in product UI; inner gaps smaller than the gap between cards; one title size across the set; text aligned to a shared left edge.
- **In a row:** equal heights, tops aligned, actions pinned to the bottom so they line up across cards.
- **Vary by importance.** A lead card twice the size of the rest says more than six equal ones.
- Avoid: an icon in a coloured tile above every title, a coloured stripe down the left edge, the same card recipe on six different kinds of content, hover lift on cards that are not links.

## 8. Tables and lists

Use a table whenever rows share the same attributes and people compare across them. Cards hide the comparison.

- **Structure:** real `table` markup with `th scope`. Full width of its container, no outer border or card around it.
- **Rules:** horizontal hairlines only; a stronger rule under the head. Zebra striping only for very wide tables.
- **Heads:** sentence case, the label style, one weight heavier, never wrapping, sticky when the table scrolls.
- **Alignment:** text left, numbers right with `tabular-nums`, units in the head rather than in every cell. The first column names the row and is one weight heavier.
- **Row height:** 32 to 40px compact, 44 to 56px comfortable; consistent throughout.
- **Row actions** sit at the right edge, visible or at least reachable by keyboard; never hover-only. The whole row may be a link when it opens a detail.
- **Sorting:** the head is a button, with `aria-sort` and a visible direction mark. Selection uses a checkbox column, with a bar of bulk actions appearing above.
- **Long content** truncates with an ellipsis only when the full value is reachable; names wrap before they truncate.
- **States:** skeleton rows while loading, an empty state inside the table frame, an error row with a retry.
- **Many rows:** paginate or virtualise past about 50 to 100; keep filters, sort and page in the URL.
- **On phones:** restack each row as a labelled block, or pin the first column and scroll the rest with a visible edge fade.

Lists follow the same thinking: a description list (`dl`) for label and value pairs, an ordered list only for real sequences, hairlines between rows rather than a box around each.

## 9. Navigation

- **Size it to the real destinations.** Four to six short nouns that never wrap. If there are two destinations, the bar is a wordmark and one action.
- **One line, 56 to 80px tall** on marketing pages, 48 to 56px in product UI. Opaque or clearly separated from content; if sticky, set `scroll-padding-top` so anchors are not hidden underneath.
- **The primary action** is the bar's one button, and it is quieter than the hero's.
- **Current location** is marked with `aria-current` and a visible cue. People should always be able to answer: where am I, where can I go, how do I get back.
- **Text links keep one weight** across states; state is a colour or a ground, so the bar does not shift.
- **Small screens:** links that do not fit go behind a menu button of at least 44px that states its open or closed state (`aria-expanded`). The primary action stays in the bar. The open menu is a full sheet with large rows, closes on Escape and on selection, and traps focus while open.
- **A skip link** to the main content is the first focusable element.
- **Product shells:** a top bar until there are more than about seven destinations, then a sidebar that collapses to a menu under 60rem. Breadcrumbs for depth, tabs for sibling views, a command palette for power users. Deep links work for every view.
- Vary the form when the page calls for it (a masthead with a large centred wordmark, a slab, a floating bar, a search-led bar), but do not invent navigation people have to learn.

## 10. Footers

- The footer closes the page: the wordmark or one closing line, the real links, the legal line. 200 to 400px tall.
- Only links that exist. Four columns of invented destinations ("Careers", "Press", "Partners") on a one-page site are filler.
- Social icons only for accounts that were supplied.
- A single line under a hairline is right for a document, a letter or a small tool.
- Photo and font credits live here, in one line.
- The current year, or no year.

## 11. Dialogs, popovers, menus, tooltips

- **A modal is the last resort.** Use it when the task needs interruption and protected focus: a confirmation, a short creation form. Otherwise edit inline, expand in place, or use a side panel or a page.
- **Use the platform:** `dialog` with `showModal()` gives a focus trap, Escape and a backdrop. The popover API gives light dismiss and top-layer stacking for menus and popovers. Both escape `overflow: hidden` ancestors.
- **A dialog** has a title, one primary action named for what it does, a cancel, and a close control. Focus moves in on open and returns to the trigger on close. Maximum height about 80dvh with internal scroll; on phones it becomes a bottom sheet.

```css
dialog { position: fixed; inset: 0; margin: auto; height: fit-content; max-height: min(80dvh, 40rem); width: min(32rem, calc(100% - 2rem)); }
dialog::backdrop { background: oklch(20% 0.02 250 / 0.5); }
```

- **Undo beats confirm.** For reversible actions, do the thing and offer Undo for 5 to 10 seconds. Keep confirmation for the irreversible, and for the truly dangerous make the user type the name of what is being destroyed.
- **Menus** open from their trigger, flip at viewport edges, support arrow keys, Enter and Escape, and close on outside click.
- **Tooltips** label icon-only controls and add secondary detail; they never hold essential information or interactive content. Show after a short delay on hover (roughly half a second or more) and immediately on focus. Nothing in a tooltip on touch devices: the label must be reachable another way.
- **Toasts** report failures and effects the user cannot see. They do not celebrate visible success. They stay long enough to read (about five seconds plus time for the action inside), stack in one corner, and are announced to screen readers with `role="status"`.

## 12. Feedback: loading, empty, error, success

Every region that loads data has four states. Drawing only the full one is drawing a quarter of the screen.

**Loading.**

- Under about 300ms: show nothing; a flash of spinner is worse than a pause.
- Known shape (list, card, table): a skeleton in that shape, static or with a slow shimmer.
- Inside a button: a spinner beside the label.
- Past a few seconds: say what is happening ("Importing 240 rows"); show real progress when it can be measured and never invent it.
- Reserve the final size so nothing jumps when content arrives.

**Empty.** There are several kinds, and each needs its own message:

| Kind | Say |
| --- | --- |
| First use | What will appear here and the one action that creates it |
| No results | What was searched or filtered, and how to widen it or clear the filter |
| Cleared (inbox zero) | That it is done; nothing to do |
| No permission | What is restricted and who can grant it |
| Failed to load | That it failed, and a retry |

One line naming what is empty, one on why it matters or what to do, one action. No bare "No data", no large sad illustration.

**Error.**

- Next to the thing that failed, not only in a toast that vanishes.
- What happened, why if known, what to do next. Keep the user's input.
- Whole-page failure: what broke, a retry, a way out.
- Never colour alone; never a raw code as the main message; never blame.

**Success.** Show the result. If the saved item is visible in the list, that is the confirmation. Reserve explicit confirmation for things with no visible effect (a message sent, a setting stored).

## 13. Pricing, testimonials, statistics

- **Pricing:** plan names as headings, the price large with its period, three to six lines of what is included, one button per plan. Emphasise the recommended plan with its button and one word, not a different card colour or a ribbon. Buttons align across plans. A monthly and yearly switch states the saving in numbers.
- **Testimonials:** only real ones, word for word, with the real name and role. The quote is the typography; no stock avatars, no star rows nobody gave. One strong quote beats three weak ones.
- **Statistics:** only supplied figures, each with unit and context ("median delivery, 2025"). Set as a row parted by hairlines, tabular numerals, no icons, no count-up.
- **Logo rows:** only logos the user supplied and may use, one colour treatment, 32 to 48px tall, split evenly across rows.
- **FAQ:** real questions in the customer's words, as rows or `details` elements; the answer starts with the answer.

## 14. Browser surfaces

The parts the browser draws still belong to the design, and they are the details most often left at defaults.

```css
::selection { background: var(--accent-soft); color: var(--ink); }
:root { accent-color: var(--accent); caret-color: var(--accent); color-scheme: light dark; scrollbar-color: var(--line-strong) transparent; }
a { text-underline-offset: 0.18em; text-decoration-thickness: from-font; }
::placeholder { color: var(--ink-3); opacity: 1; }
html { -webkit-tap-highlight-color: transparent; }  /* only if :active styles replace it */
```

Also: a favicon, a `theme-color` meta that matches the page ground, a title in the page's own words, a one-sentence description, and a share image.

## 15. Which library for which job

Check `package.json` first and use what the project already has. When nothing is installed and the job is past plain HTML and CSS, these are dependable choices in a React project:

| Job | Reach for |
| --- | --- |
| Accessible unstyled primitives (dialog, popover, menu, select, tabs) | Base UI or Radix; or a styled layer such as shadcn/ui when the project uses Tailwind |
| Command palette | cmdk |
| Toasts | Sonner |
| Drawer or bottom sheet | Vaul |
| Verification code input | input-otp |
| Icons | Lucide; Phosphor or Heroicons if already present |
| Charts | Recharts for general use; hand-written SVG for a single simple chart |
| Long lists and large tables | a virtualiser (Virtuoso, TanStack Virtual) |
| Drag and drop | dnd kit |
| Conditional class names and variants | clsx, with cva when a component has real variants |
| Theme switching without a flash | next-themes in Next.js; elsewhere a four-line inline script |

On a static page, native `dialog`, `details`, the popover API and a few lines of script cover most needs without a dependency. Do not hand-build a focus trap, a combobox or a toast queue when a maintained one exists.
