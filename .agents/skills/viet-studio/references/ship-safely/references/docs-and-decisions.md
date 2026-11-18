# Documentation and decision records

Code shows what was built. It does not show why, what was rejected, or which constraint forced the choice. Write that part down, in the same change that makes the decision, and nothing else.

Do not document obvious code, restate what a line already says, or write docs for a throwaway prototype.

## Architecture decision records

### When to write one

- Choosing a framework, library or major dependency
- Designing a data model or schema
- Choosing an authentication strategy
- Choosing an API style
- Choosing build tooling, hosting or infrastructure
- Any decision that would be expensive to reverse

A useful test: would a new teammate, or an agent six months from now, be tempted to redo this decision without knowing it was already made? Ten minutes of writing prevents the two-hour debate.

### Match the repository first

Before creating a record, look for an existing convention: earlier ADRs, project instructions, an ADR tool's configuration file. If one exists, it overrides the defaults here.

- **Location and format:** the same directory, extension and markup as the existing records.
- **Numbering and naming:** continue the sequence and the file name pattern. Do not restart at 001 or add a second scheme.
- **Headings:** reuse the project's section names.

If the evidence conflicts (two directories, two numbering schemes), say so and ask instead of adding a third. Only with no convention at all, use `docs/decisions/NNNN-short-title.md` and the template in `assets/adr-template.md`.

### What makes a record useful

- **Context states constraints,** not background. "Small team, no dedicated ops, data is relational" is what a reader needs to judge whether the decision still holds.
- **Alternatives are real,** each with the reason it lost. A record with no rejected options records a preference, not a decision.
- **Consequences include the costs** you accepted, not only the benefits.
- **One decision per record.**

### Lifecycle

```
Proposed -> Accepted -> Superseded by ADR-NNNN, or Deprecated
```

Never delete or rewrite an accepted record. When the decision changes, write a new record that references the old one, and update only the old record's status line. The old reasoning is the history.

## Comments

Comment the why and the trap, not the what.

```typescript
// Wrong: restates the code.
// Increment counter by 1
counter += 1;

// Right: records intent and a known gap.
// Fixed window that opens on the first request after the previous one expires,
// not on a clock boundary. A client can spend the full limit just before a
// reset and again just after.
if (now - windowStart > WINDOW_MS) {
  counter = 0;
  windowStart = now;
}
```

- Document known gotchas where they bite, and point to the ADR for the full reasoning.
- Do not leave a TODO for something you should do now.
- Do not leave commented-out code. Version control has it.

## API documentation

For exported functions and public interfaces, document next to the types: what it does, each parameter, the return value, the errors it raises, and one example.

```typescript
/**
 * Creates a task.
 *
 * @param input - Title is required; description is optional.
 * @returns The created task with server-generated id and timestamps.
 * @throws {ValidationError} If the title is empty or longer than 200 characters.
 * @throws {AuthenticationError} If there is no authenticated user.
 *
 * @example
 * const task = await createTask({ title: 'Buy groceries' });
 */
export async function createTask(input: CreateTaskInput): Promise<Task> {
  // ...
}
```

For HTTP APIs, keep a machine-readable description (OpenAPI or the GraphQL schema) generated from or checked against the implementation, so it cannot drift silently. Interface design itself belongs to `api-contracts`.

## README

A README answers, in this order:

1. What this project is, in one paragraph.
2. Quick start: clone, install, configure the environment, run. Each as a command that works when pasted.
3. Commands: a table of the development, test, build and lint commands.
4. Architecture: a short map of the structure and the key decisions, linking to ADRs.
5. How to contribute: conventions and the PR process.

A README that does not get someone from clone to running is not finished.

## Documentation for agents

Project instruction files, specs and ADRs are read by agents as well as people.

- Keep project conventions in the instruction file the tooling loads, and keep it current.
- Record decisions so an agent does not re-decide them.
- Put gotchas inline where an agent editing that code will see them.

For writing these files well, use `skill-forge`.

## Has this doc gone stale?

A document that was true when written still reads as authoritative after the code moves on. Decide from version control, not from how confident the doc sounds:

```bash
code=$(git log -1 --format=%H -- src/rate-limiter.js)
doc=$(git log -1 --format=%H -- docs/rate-limiter.md)
if [ "$code" = "$doc" ]; then echo "current: changed together"
elif git merge-base --is-ancestor "$doc" "$code"; then echo "stale: code changed after the doc"
elif git merge-base --is-ancestor "$code" "$doc"; then echo "current: doc changed after the code"
else echo "cannot tell"; fi
```

Unordered history (divergent branches, a rebase, a shallow clone) means "cannot tell". Report that; never report it as current.

When you correct a doc that keeps its own dated change log, append an entry that says why it changed. Do not rewrite or collapse earlier entries: version control keeps the old text, but the log is the only record of the reasons.

## Editing documentation prose

After the technical content is right:

1. Mark what must survive the edit: names, numbers and units, commands, paths, links, conditions, trade-offs, stated uncertainty. Check them against the code; flag what you cannot substantiate.
2. Replace stock introductions, promotional adjectives and repeated summaries with the concrete information the reader needs. Do not replace an unsupported claim with an invented example or a stronger guarantee.
3. Compare the result with the original. Restore any lost qualifier, and run the commands and examples again.

For the prose craft, use `plain-writing`.

## Checklist

- [ ] An ADR exists for each decision that would be costly to reverse, in the repository's existing format
- [ ] Superseded records are kept, with status updated
- [ ] README gets a newcomer from clone to running
- [ ] Public functions and endpoints document parameters, results and errors
- [ ] Known gotchas are commented where they occur
- [ ] No commented-out code and no stale TODOs
- [ ] Changelog entry written with the change
- [ ] Docs changed in the same PR as the code they describe
- [ ] A doc whose freshness could not be determined is reported as "cannot tell"
