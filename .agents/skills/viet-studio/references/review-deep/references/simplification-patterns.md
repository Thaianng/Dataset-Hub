# Simplification patterns

A catalog of moves for making working code easier to read without changing what it does. Each entry is a concrete signal and its remedy. Apply one at a time, run the tests after each, and stop when the next move would trade clarity for brevity.

## Before touching anything

Answer these for the code in question. If you cannot, read more first.

- What is it responsible for, what calls it, and what does it call?
- Which tests pin its behavior? If none, write characterization tests before simplifying (see `test-first`).
- What are its error paths and edge cases?
- Why might it look this way? Check the history of the lines: a performance fix, a platform quirk or a past incident often explains an odd shape. If the reason still holds, leave it and add a comment saying why.

Behavior means all of it: return values, thrown errors and their types, side effects and their order, logging that something else depends on, timing where callers rely on it.

## Structure

| Signal | Remedy |
|---|---|
| Nesting three or more levels deep | Guard clauses that return early; extract the inner block into a named function |
| A function over about 50 lines doing several things | Split by responsibility; the names of the pieces become the outline |
| Nested ternaries | `if` chain, `switch`, or a lookup object |
| Boolean flag parameters, `render(true, false)` | An options object, or two functions |
| The same condition tested in several places | One well-named predicate |
| A chain of `if` on a type or status field | A lookup table or dispatcher keyed on that field |
| Orchestration and business rules interleaved | Separate them so each reads alone |

Guard clauses:

```python
# Before
def process(data):
    if data is not None:
        if data.is_valid():
            if data.has_permission():
                return do_work(data)
            else:
                raise PermissionError("No permission")
        else:
            raise ValueError("Invalid data")
    else:
        raise TypeError("Data is None")

# After: same errors, same order of checks
def process(data):
    if data is None:
        raise TypeError("Data is None")
    if not data.is_valid():
        raise ValueError("Invalid data")
    if not data.has_permission():
        raise PermissionError("No permission")
    return do_work(data)
```

Ternary chain to explicit steps:

```ts
// Before
const label = isNew ? 'New' : isUpdated ? 'Updated' : isArchived ? 'Archived' : 'Active';

// After
function statusLabel(item: Item): string {
  if (item.isNew) return 'New';
  if (item.isUpdated) return 'Updated';
  if (item.isArchived) return 'Archived';
  return 'Active';
}
```

Conditional chain to lookup:

```ts
// Before
function icon(kind: string) {
  if (kind === 'error') return 'x-circle';
  else if (kind === 'warning') return 'alert';
  else if (kind === 'success') return 'check';
  else return 'info';
}

// After
const ICONS: Record<string, string> = { error: 'x-circle', warning: 'alert', success: 'check' };
const icon = (kind: string) => ICONS[kind] ?? 'info';
```

Dense accumulation to a named step:

```ts
// Before
const counts = items.reduce((acc, item) => ({ ...acc, [item.id]: (acc[item.id] ?? 0) + 1 }), {} as Record<string, number>);

// After
const countById = new Map<string, number>();
for (const item of items) countById.set(item.id, (countById.get(item.id) ?? 0) + 1);
```

The second version also stops copying the accumulator on every iteration. If callers need a plain object, convert at the end; changing the returned type is a behavior change.

## Names and comments

| Signal | Remedy |
|---|---|
| `data`, `result`, `temp`, `val`, `item` with no context | Name the content: `userProfile`, `validationErrors` |
| Abbreviations: `usr`, `cfg`, `evt` | Full words, except universal ones such as `id`, `url`, `api` |
| A name that lies: `getUser` that also writes | Rename to what it does, or split it |
| A comment that restates the line | Delete it |
| A comment that says why: a workaround, a constraint, an ordering requirement | Keep it; code cannot express intent |

Match the project's existing vocabulary. Renaming to your own preference is churn.

## Redundancy

| Signal | Remedy |
|---|---|
| The same five or more lines in several places | Extract a shared function, once the copies are truly the same rule and not just similar text |
| A wrapper that only forwards its arguments | Call the underlying function directly |
| A factory, strategy or interface with one implementation and no test seam | Use the implementation directly |
| A cast to a type already inferred | Remove it |
| `async` function that only returns an awaited call | See the caveat below |
| Verbose assignment or boolean return | Collapse it |
| Unreachable branches, unused variables and imports, commented-out blocks | Remove, after confirming nothing refers to them |

```ts
// Before
function isValid(input: string): boolean {
  if (input.length > 0 && input.length < 100) {
    return true;
  }
  return false;
}
// After
const isValid = (input: string) => input.length > 0 && input.length < 100;

// Before
const active: User[] = [];
for (const user of users) {
  if (user.isActive) active.push(user);
}
// After
const active = users.filter((user) => user.isActive);
```

## Rewrites that look safe and are not

These are the simplifications that quietly change behavior. Check each before applying.

| Rewrite | What changes |
|---|---|
| `if (a) x = a; else x = b;` to `x = a \|\| b` | Identical only if the original tested truthiness. If it tested for null or undefined, `\|\|` now also replaces `0`, `''` and `false`; use `??` |
| Removing `async` and `await` from `return await f()` | Inside a `try` block the `await` is what lets `catch` and `finally` see the rejection. Also, a synchronous throw before the call now escapes as an exception instead of a rejected promise, and the function drops out of async stack traces |
| Merging two similar functions behind a flag | Creates the boolean-parameter smell and couples two rules that will diverge |
| Replacing a loop with `map` or `filter` when the loop had `break`, `await` or side effects in order | Changes short-circuiting, concurrency or ordering |
| Deduplicating two blocks that are the same by coincidence | The next requirement changes one of them and the shared helper grows a flag |
| Removing a "redundant" null check | The type says it cannot be null; the data from the network says otherwise |
| Removing a `try`/`catch` that "only rethrows" | It may add context, convert the error type, or run cleanup |
| Reordering independent-looking statements | Side effects and evaluation order may matter to a caller |

When in doubt, keep the original and flag it rather than rewrite it.

## When the abstraction should stay

Do not inline or delete when:

- the helper gives a concept a name that makes call sites readable
- the seam exists so tests can substitute a dependency
- the indirection isolates a third-party API that is expected to change
- the "duplicate" code encodes two different business rules that happen to match today

And do not keep an abstraction only because it might be useful later. If nothing uses the flexibility now, it is cost without return; it can be reintroduced when a second case arrives.

## Dead code

After a refactor or a replacement, look for what became unused and list it:

```
Now unused:
- formatLegacyDate() in src/utils/date.ts: replaced by formatDate()
- OldTaskCard in src/components/: no remaining imports
- LEGACY_API_URL in src/config.ts: no references
Remove these?
```

Ask before deleting anything you did not create in this task. Exports may be used by code outside the repository, by dynamic lookup, or by configuration that a text search will not find.

## Sizing and sequencing

- One simplification per commit where practical; never batch several into one untested edit.
- If the pass would touch more than about 500 lines mechanically, automate it (a codemod or a scripted replace) and review the script and a sample, not every line.
- Keep the pass out of feature and bug-fix changes.
- If the simplified version turns out longer, harder to follow or harder to review than the original, revert it. Not every attempt works.

## Checks before calling it done

- Existing tests pass with no test edited.
- Build, type check and linter are clean, with no new warnings.
- No error handling was removed or weakened.
- The diff contains only the simplification.
- A reader new to the code would follow the new version faster; if you are unsure, it probably is not simpler.
