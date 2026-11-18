# Accessibility basics in components

The floor every component clears (WCAG 2.1 AA), written for whoever is building the component. A full audit of an existing interface belongs to `ui-audit`.

## Native elements first

| Need | Use | Not |
|---|---|---|
| An action | `<button type="button">` | `<div onClick>` |
| Navigation | `<a href>` or the router's link | A button that calls `router.push` |
| A choice from a short list | `<select>`, radio group | A custom dropdown without the listbox pattern |
| A toggle | `<input type="checkbox">`, or `<button aria-pressed>` | A styled span |
| A modal | `<dialog>` with `showModal()`, or a headless dialog | A positioned div |
| Grouped form fields | `<fieldset>` with `<legend>` | A heading above some inputs |

Native elements bring focus, keyboard behavior, role and state for free. If you must build a `div` button, it needs `role="button"`, `tabIndex={0}`, activation on Enter at keydown and on Space at keyup (with the default scroll prevented at keydown). That is more code than the button.

For composite widgets (menu, tabs, combobox, listbox, dialog, tooltip), follow the WAI-ARIA authoring practices pattern exactly, including its key bindings, or use a headless library that implements it. A partial implementation is worse than a native control.

## Keyboard

- Every interactive element is reachable with Tab, in an order that matches the visual order.
- Focus is always visible. Style the outline; do not remove it. `:focus-visible` shows it for keyboard users without showing it on mouse clicks.
- Custom widgets respond to the expected keys: Enter and Space activate, Escape closes, arrow keys move within a group.
- No traps: the user can always Tab away, except inside an open modal, where focus is contained on purpose.
- Only `tabIndex={0}` (in the natural order) and `tabIndex={-1}` (focusable from code). A positive value reorders the whole page.
- A "skip to content" link is the first focusable element and becomes visible on focus.

## Focus management

```tsx
function Dialog({ open, onClose, title, children }: DialogProps) {
  const ref = useRef<HTMLDialogElement>(null)

  useEffect(() => {
    const dialog = ref.current
    if (!dialog) return
    if (open && !dialog.open) dialog.showModal() // moves focus in, traps it, enables Escape
    if (!open && dialog.open) dialog.close()     // returns focus to the opener
  }, [open])

  return (
    <dialog ref={ref} onClose={onClose} aria-labelledby="dialog-title">
      <h2 id="dialog-title">{title}</h2>
      {children}
      <button type="button" onClick={onClose}>Close</button>
    </dialog>
  )
}
```

- When a dialog opens, focus moves into it; while open, focus stays inside; on close, focus returns to the element that opened it.
- After a client-side route change, move focus to the new page's main heading or main region, or screen reader users hear nothing.
- When content is removed (a deleted row, a dismissed toast), move focus to a sensible neighbor instead of letting it fall to the document body.

## Names and labels

```tsx
<button aria-label="Close dialog"><XIcon aria-hidden="true" /></button>

<label htmlFor="email">Email</label>
<input id="email" type="email" autoComplete="email" />

<input type="search" aria-label="Search tasks" />
```

- Every input has a label. Visible is better than `aria-label`; a placeholder is not a label.
- Icon-only buttons have an `aria-label`; decorative icons are `aria-hidden`.
- Link and button text describes the destination or action. Not "click here".
- Images have `alt`: a description when the image carries meaning, `alt=""` when it is decoration.
- Use `useId()` to generate matching `id` and `htmlFor` values in reusable components.

## Structure

- One `<h1>` per page; heading levels do not skip. Do not use heading elements for styling.
- Landmarks: `<header>`, `<nav>`, `<main>`, `<footer>`. Label a second `<nav>` (`aria-label="Breadcrumb"`).
- Lists of things are `<ul>` or `<ol>`. Tables of data use `<th scope>`.
- `<html lang>` is set, and the page has a descriptive `<title>` that changes with the route.

## Forms

- Mark required fields in text or with a symbol explained once, not by color alone.
- Tie each error to its field and make it specific:

```tsx
<label htmlFor="pw">Password</label>
<input id="pw" type="password" aria-invalid={!!error} aria-describedby={error ? 'pw-error' : undefined} />
{error ? <p id="pw-error" role="alert">{error}</p> : null}
```

- On a failed submit, summarize the errors at the top, move focus to the summary or the first invalid field.
- Use `autoComplete` values for known fields (`email`, `name`, `current-password`, `one-time-code`).
- Do not disable the submit button as the only signal that something is wrong; say what is wrong.

## Dynamic content

| Attribute | Announced | Use for |
|---|---|---|
| `role="status"` or `aria-live="polite"` | At the next pause | Saved, loaded, result counts |
| `role="alert"` or `aria-live="assertive"` | Immediately | Errors, time-critical warnings |

The live region must exist in the DOM before its text changes; a region mounted together with its message is often not announced.

```tsx
<div className="space-y-3" role="status" aria-busy="true" aria-label="Loading tasks">
  {/* skeleton rows */}
</div>
```

## States every data view needs

- **Loading:** a skeleton shaped like the content, marked busy. Spinners are for actions, not for content areas.
- **Empty:** why it is empty and what to do next ("No tasks yet. Create one."), with the action. "No results" offers to change or clear the filter instead.
- **Error:** what failed, in plain words, and a retry. Keep any stale content visible.
- **Success after a mutation:** a status announcement, and optimistic updates that roll back on failure.

Do not show the empty state while the first load is still in flight.

## Visual requirements a component can break

- Text contrast at least 4.5:1; large text (24 px, or about 18.7 px bold) at least 3:1; interactive component boundaries and icons at least 3:1 against their background. A ratio just under the threshold fails; do not round up.
- Color is never the only signal: pair it with an icon, text or pattern.
- Touch targets at least 44 by 44 CSS pixels; extend the hit area with padding if the visual is smaller.
- Layout survives 200 percent text zoom and a 320 px wide viewport without horizontal scrolling.
- Respect `prefers-reduced-motion`: remove or shorten non-essential animation.
- Nothing flashes more than three times per second; no media autoplays with sound.

## Testing

1. Tab through the whole flow without a mouse. Can you reach, see and operate everything, and get back out?
2. Run an automated checker (axe, Lighthouse) and fix what it reports. It catches roughly a third of real problems.
3. Use a screen reader on the main flow: are names, roles, states and changes announced?
4. Zoom text to 200 percent and narrow the window to 320 px.

Use the tooling the project already has. If none exists, do steps 1 and 4 by hand and say which checks were not run.

## Common mistakes

| Mistake | Effect | Fix |
|---|---|---|
| `div` or `span` as a button | No focus, no keyboard, no role | `<button>` |
| Outline removed | Keyboard users cannot see where they are | Style `:focus-visible` |
| Placeholder used as label | Disappears on input; low contrast | A real label |
| Missing `alt` | Image is invisible or read as a file name | Descriptive or empty `alt` |
| Custom dropdown with no ARIA | Unusable without a mouse | Native `<select>` or the full listbox pattern |
| Empty link or button | Announced as "link" or "button" only | Text or `aria-label` |
| `tabIndex` above 0 | Tab order broken page-wide | 0 or -1 only |
| Error shown in red only | Missed by color-blind users | Add text and an icon; tie it to the field |
| Toast as the only error report | Vanishes before it is read | Inline message near the cause |
