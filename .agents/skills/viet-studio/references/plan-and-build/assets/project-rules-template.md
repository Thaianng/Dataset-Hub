# Project: [name]

[One sentence on what this is and who uses it.]

## Stack

- [Language and runtime with version]
- [Framework with version]
- [Other dependencies whose version changes how code is written]

## Commands

- Dev: `[command]`
- Build: `[command]`
- Test (all): `[command]`
- Test (one file): `[command]`
- Lint: `[command]`
- Type check: `[command]`

## Layout

- `[dir/]`: [what lives here]
- `[dir/]`: [what lives here]
- Tests: [colocated as `name.test.ext` | under `tests/`]

## Conventions

Only what a newcomer would get wrong and the linter does not catch.

- [for example: named exports only]
- [for example: use the existing error classes in `src/lib/errors`; do not throw strings]
- [for example: no new dependency without asking]

## Example of the house style

```
[one short, real piece of code from this project]
```

## Boundaries

- Always: [run the test command before committing; read a file before editing it]
- Ask first: [schema changes, new dependencies, CI or deploy config, deleting files]
- Never: [commit secrets or .env files, edit vendored or generated code, skip or delete a failing test]

## Where things are written down

- Spec: `[path]`
- Plan and tasks: `[path]`
- Quality bar: `QUALITY-BAR.md`. Read it before writing code. Do not weaken it to make a change pass.

## Known traps

- [something that has gone wrong more than once, and what to do instead]
