# Spec: [project or feature name], V[N]

Status: draft | approved on [date] by [who] | implemented
Intent: [link to or paste of the six-line intent statement]

## Objective

[What is being built and why, in three to five sentences. Who uses it and in what situation.]

## Assumptions

- [Assumption 1, for example: web only, no native client]
- [Assumption 2]

## Success criteria

Each row needs an observable and a way to check it. If the "Verified by" cell cannot be
filled, rewrite the criterion.

| # | Criterion | Threshold | Verified by |
|---|---|---|---|
| 1 | [User can ...] | [number, or "works"] | [test name, command, or manual step] |
| 2 | [Under condition X, the system ...] | | |
| 3 | Must not change: [existing behavior] | [identical] | [existing test or comparison] |

## Out of scope (deferred)

One line each: what, and why it waits. New ideas that arrive during the build go here.

- [Idea]: [reason]

## Tech stack

[Language, framework, key dependencies with versions, read from the manifest]

## Commands

Full commands with flags, exactly as they should be run.

```
Dev:        [command]
Build:      [command]
Test:       [command]
Lint:       [command]
Type check: [command]
```

## Project structure

```
[dir/]   [what lives here]
[dir/]   [what lives here]
```

## Code style

[One real snippet from this project that shows naming, structure, and error handling.
Add at most three conventions the snippet does not show.]

## Testing strategy

[Framework, where tests live, which level (unit, integration, end to end) covers which
concern, and any coverage expectation. Details belong to the `test-first` skill.]

## Boundaries

- Always: [for example run the test command before committing; validate external input]
- Ask first: [for example schema changes, new dependencies, CI configuration]
- Never: [for example commit secrets, edit vendored code, delete or skip a failing test]

## Open questions

- [Unresolved item that needs a human decision] (owner: [who])

---

## Capability map (only when the request bundles several capabilities)

Fill this in and get it approved before writing any module spec. Then write one spec per
module, named `SPEC-<module-id>.md`, in build order.

| Module id | Responsibility | Depends on |
|---|---|---|
| [kebab-case-id] | [one line] | [ids, or none] |

Build order: [id] then [id], [id] then [id]

Rules: ids never change once chosen; dependencies point one way; two modules that need
each other are one module; the contract between two modules is written in the spec of
the module that provides it.
