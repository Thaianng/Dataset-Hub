# UI copy

Read this before writing or revising interface text: labels, buttons, errors, empty and loading states, confirmations, form help, notifications. Interface words exist to help someone understand a screen and act on it. Give them the same economy as spacing and colour. For layout and visual hierarchy use `ui-craft`; for auditing a whole interface use `ui-audit`.

## Work on the flow, not the string

Read the whole path a user takes (the button, the dialog it opens, the error it can raise, the confirmation at the end) before changing any single string. Most copy problems are inconsistencies between screens. For each state decide, in this order:

1. the one fact the user needs now;
2. the action available next;
3. context that would change their decision;
4. the tone that fits the moment.

Say each idea once. If the heading already explains the state, the line under it adds something new or goes.

Ask before changing a factual claim, legal wording, or a term that may be domain vocabulary the users rely on.

## Naming

- Use the user's word for the thing. "Billing", where the code says subscription entitlements. "Team", where the database says org.
- Describe what something does. Do not sell it inside the product: "Export as PDF", never "Powerful export options".
- One name per concept everywhere: navigation, headings, buttons, emails, docs. Keep a short glossary when the product is larger than a few screens, and do not vary words for elegance.
- Sentence case for everything, including buttons and headings. No all-caps labels, no exclamation marks, no trailing arrows on links.

## Buttons and links

A button is a verb plus its object and says what happens when it is pressed.

| Weak | Better | Why |
| --- | --- | --- |
| Submit | Send message | Names the outcome |
| OK | Save changes | The user does not have to reread the dialog |
| Yes / No | Delete project / Keep project | Each choice is readable on its own |
| Click here | Download the invoice (PDF) | Link text makes sense out of context, including to a screen reader |
| Learn more | See pricing | Says where it goes |
| Continue | Continue to payment | Says what comes next when the step matters |

- The action keeps its name through the flow: "Send invoice" leads to "Invoice sent", "Archive" to "Archived", with the same noun.
- Describe the result, never the gesture ("Open settings", not "Click to open").
- At most one primary action per view, and each action has one wording wherever it appears.
- Destructive actions name the object and the consequence: "Delete 3 photos. This cannot be undone." Prefer an undo over a confirmation when recovery is safe. When a confirmation is needed, the button repeats the action from the question.

## Errors

A useful error answers three questions:

1. What failed?
2. Why, if known and useful?
3. What can the user do now?

| Weak | Better |
| --- | --- |
| Something went wrong. | Could not save your changes. Check your connection and try again. |
| Invalid input. | Enter a date after today. |
| Error 413 | This file is 31 MB. The limit is 25 MB: compress it or choose another. |
| Oops! We couldn't find that page. | This page does not exist. Go to your projects. |
| You entered the wrong password. | That password does not match this email. Reset your password. |

- Write in the interface's voice. No apology, no blame, no exclamation mark, and no joke when money, data, privacy or access is involved.
- Do not show an internal code as the message. Put it in small text after the message if support needs it.
- Do not promise a cause or a fix the system cannot know. "Try again in a few minutes" only when that will work.
- Say what was preserved: "Your draft is saved."
- Put validation next to the field, say what to type, and state format rules before submission.

## Forms

- Labels are persistent and say what goes in ("Arrival date"). A placeholder is an example and never the label.
- Explain why a field is asked for only when it is not obvious ("Phone, only for delivery questions").
- Mark required or optional consistently; mark whichever is the minority.
- The confirmation after sending names what was sent in the button's own words: "Send request" leads to "Request sent. We reply within one working day." Promise a time only when the business keeps it.

## Empty, loading and success states

- An empty state says what belongs here and offers the first action: "No notes yet. Create your first note." Distinguish first use, no search results, active filters hiding results, missing permission, and failure. Each needs different words.
- Loading text names the real operation when the wait is long enough to read it ("Importing 240 rows"). Show real progress or none; never animate invented progress.
- Success confirms the outcome briefly. Add the next consequence only when it changes what the user should do ("Invoice sent. It is due on 1 December.").

## Help text and accessibility

- Helper text answers the question the user would ask at that control. If it restates the label, delete it.
- Icon-only buttons need an accessible name that matches the visible outcome.
- Alt text conveys the information in the image; decoration gets empty alt.
- Do not rely on colour, an icon or punctuation alone to carry meaning.

## Tone by moment

The voice stays the same; the tone moves with the stakes.

| Moment | Tone |
| --- | --- |
| Routine success | Brief, neutral |
| First use, empty state | Inviting, one clear action |
| Error blocking work | Plain and specific; warmth is fine, humour is not |
| Payment, deletion, privacy, access | Serious and exact; state consequences |
| Marketing surfaces inside the app | Still descriptive; no hype |

## Writing for translation

- Write whole sentences. Do not assemble messages from fragments ("You have " + n + " new " + noun), because word order differs between languages.
- Keep numbers and names as variables translators can move, and plan for plurals.
- Leave room for longer text. As a working margin, expect a translated string to run about a third longer than a short English one, and check the layout with the longest language.
- Avoid idioms and puns in strings that will be translated.
- For Vietnamese strings, see the UI section of `references/vietnamese.md`.

## Check

Walk the flow in the running interface, or in screenshots, and confirm:

- someone without product knowledge can say what each screen is for and what each button does;
- every error and empty state gives a next step;
- each concept and each action has one name from start to finish (list the nouns and verbs used; duplicates are findings);
- the text survives a narrow screen, a long name, zero, one and many items, and 200% zoom;
- nothing is shorter at the cost of the recovery step. The final copy is as short as it can be without losing meaning.

Report the list of strings changed as before and after, plus any term that needs a decision from the product owner.
