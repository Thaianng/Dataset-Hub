# Implementation plan: [feature or project name]

Source spec: [path, or "none: requirements in the request of [date]"]
Status: draft | approved on [date] | in progress | complete
Tasks tracked in: this file | tasks/todo.md | [tracker and project]

## Overview

[One paragraph: what is being built and the order of attack.]

## Decisions

- [Decision and the reason for it]
- [Decision and the reason for it]

## Dependency order

[What must exist before what, for example: schema, then types, then endpoint, then client, then UI.
Name the riskiest piece and where it sits in the order.]

## Tasks

Sizes: XS 1 file, S 1 to 2, M 3 to 5. Anything larger is split before work starts.

### Task 1: [short title with no "and"]

Description: [one paragraph: what a user or caller can do when this is finished]

Acceptance criteria (three at most):
- [ ] [specific, checkable condition]
- [ ] [specific, checkable condition]

Verification:
- [ ] Tests: `[focused test command]`
- [ ] Build: `[build command]`
- [ ] Runtime: [what to call, run, or open, and what should be seen]

Depends on: [task numbers, or none]
Files likely touched: `[path]`, `[path]`
Size: [XS | S | M]
Evidence: [filled in when done: command, result, date]

### Task 2: [title]

[same fields]

### Task 3: [title]

[same fields]

### Checkpoint A (after tasks 1 to 3)

- [ ] Full test suite passes: `[command]`
- [ ] Build is clean: `[command]`
- [ ] Core flow works end to end: [steps]
- [ ] Floor guard exits 0, or findings are recorded exceptions
- [ ] Reviewed with [who] before continuing

### Task 4: [title]

[same fields]

### Checkpoint B: complete

- [ ] Every acceptance criterion in the spec is met, with evidence
- [ ] Definition of done checked
- [ ] Ready for review

## Parallel work

- Can run in parallel: [independent slices, tests for finished work, docs]
- Must be sequential: [migrations, shared state, dependency chains]
- Needs a contract first: [slices sharing an interface, and where the contract is written]

## Risks

| Risk | Impact | Mitigation |
|---|---|---|
| [risk] | [high, medium, low] | [what reduces it, and which task tests it early] |

## Noticed, not in scope

- [observation made during the work that deserves its own task]

## Open questions

- [question that needs a human answer] (blocks task [n])

## Session handoff

Last updated: [date]
Next task: [number]
Working tree: [clean | uncommitted changes in: paths]
Last verification: `[command]`: [result]
