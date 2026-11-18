# Evolving and retiring an interface

Code is a liability: every line needs tests, patches and attention from whoever works nearby. Removing an interface that no longer earns its keep is real work with a real payoff, and it fails in a predictable way: someone announces a deprecation, provides no tooling, and three years later both versions are still running.

## Should it be deprecated?

Answer in order and stop at the first "no":

1. Does it still provide value nothing else provides? If yes, maintain it properly.
2. How many consumers depend on it? Get a number from logs, metrics or a dependency search, not from memory.
3. Does a replacement exist and run in production? If not, build and prove the replacement first.
4. What does migration cost each consumer? If it can be automated, automate it and do it for them.
5. What does keeping it cost over the next two to three years: security exposure, maintenance time, the complexity it adds to every nearby change?

Deprecate when (5) clearly exceeds (4) summed over (2).

## Advisory or compulsory

| | Advisory | Compulsory |
|---|---|---|
| Use when | The old path is stable and merely worse | Security risk, blocks other work, or unsustainable cost |
| Mechanism | Warnings, docs, nudges; consumers move on their own schedule | A removal date, with tooling and support |
| Risk | Stays "deprecated" forever | Breaks consumers if tooling is missing |

Default to advisory. Choose compulsory only when you are prepared to supply the migration path, because a deadline alone does not migrate anyone. An advisory deprecation with no progress after two review cycles should be either escalated to compulsory or withdrawn.

## Choosing a window

- Longer than the slowest consumer's release cycle. A mobile app that ships monthly and has users two versions behind needs months, not weeks.
- Longer than the longest periodic job. Month-end and year-end batch consumers appear in usage data only then.
- For public HTTP APIs, six to twelve months is common; for internal interfaces, the window is "until measured usage is zero for one full business cycle".
- State the date in the notice, in the docs, in the changelog and, for HTTP, in response headers.

## The migration procedure

1. **Build and prove the replacement.** It covers every critical use of the old interface and has run in production.
2. **Instrument the old path.** Count calls by consumer. Without this, step 6 is a guess.
3. **Announce** with the notice in `assets/deprecation-notice.md`: what, why, the replacement, the date, concrete steps.
4. **Signal at the point of use.** Compiler or lint deprecation markers for code, `@deprecated` in schemas, a log line with the caller's identity, and for HTTP the `Deprecation` and `Sunset` response headers with a `Link` to the migration guide.
5. **Migrate consumers one at a time.** For each: find every touchpoint, switch it, verify behavior matches, remove references to the old path. If you own the interface, do this work or provide the codemod; do not leave consumers to work it out.
6. **Verify zero usage** over the full window from telemetry, then remove.
7. **Remove completely:** the code, its tests, its docs, its configuration, its flags, and finally the deprecation notices themselves.

Do not add features to a deprecated interface. Every addition is a new reason not to migrate.

## Hyrum's law during migration

Consumers depend on behaviors the old interface never documented: ordering, timing, error text, bugs. A replacement that matches the documented contract can still break them. Before moving a consumer:

- replay recorded production requests against both implementations and diff the responses
- or run the new path in shadow mode beside the old one and compare
- decide deliberately, per difference, whether the new behavior is a fix or a break, and write the answer in the migration guide

## Patterns

### Adapter

Keep the old interface as a thin shell over the new implementation. Consumers do not change; the old implementation can be deleted at once.

```typescript
class LegacyTaskService implements OldTaskAPI {
  constructor(private next: NewTaskService) {}

  async getTask(id: number): Promise<OldTask> {
    const task = await this.next.findById(String(id));
    return { id: Number(task.id), title: task.title, done: task.status === 'done' };
  }
}
```

Use when consumers are numerous or outside your control. The adapter still has to be retired; give it its own removal date.

### Strangler

Run both systems and move traffic in steps: 0 percent, a canary of about 10 percent, 50 percent, 100 percent, then remove the old system once it has served nothing for the full window. Use when the replacement is a different system rather than a different signature.

### Flag-driven cutover

```typescript
function taskService(userId: string): TaskService {
  return flags.isEnabled('new-task-service', { userId }) ? newTaskService : oldTaskService;
}
```

Use when you control the call sites and want to move consumers or user cohorts one at a time with an instant way back. Remove the flag when the cutover finishes. Rollout stages and thresholds belong to `ship-safely`.

## Database schema changes: expand and contract

A schema change is the riskiest migration because data cannot be rolled back by reverting a deploy. The failure is coupling the schema change to the code change: during any rollout, old and new code run at the same time, and one of them queries a column that does not exist. Never change a column in place.

Renaming `name` to `full_name`:

| Step | Change | Deploy |
|---|---|---|
| 1. Expand | Add `full_name`, nullable | Old code ignores it |
| 2. Dual-write | App writes both columns on every insert and update | |
| 3. Backfill | Copy `name` to `full_name` for existing rows, in batches | No deploy; a throttled job |
| 4. Switch reads | App reads `full_name`, still writes both | Let it bake |
| 5. Stop writing | App writes only `full_name` | |
| 6. Contract | Drop `name` | A separate, later deploy |

Each step is deployable and reversible alone. If step 4 misbehaves, roll the code back and `full_name` is still being populated.

Rules:

- **Additive first, destructive last and alone.** A new nullable column, table or index is safe in any deploy. Drops and renames get their own deploy after no running code references the old shape.
- **Write and run the down migration before merging.** A migration you cannot reverse is a deploy you cannot roll back.
- **Backfill in throttled batches off the hot path.** One `UPDATE` across millions of rows locks the table.
- **Build large indexes without blocking writes** (in PostgreSQL, `CREATE INDEX CONCURRENTLY`).
- **Adding a NOT NULL constraint or a default to a large table** can rewrite or lock it depending on the engine and version; check before running it on production data.
- **Gate a risky cutover with a flag** so reads can switch back without a deploy.

The same sequence applies to any shared data shape: message formats, cache entries, stored JSON documents, persisted client state.

## Ownerless code

Code with active consumers and no owner cannot stay as it is. Signs: no commits for six months or more while callers remain, failing tests nobody fixes, dependencies with known vulnerabilities, docs that describe systems that no longer exist. Either assign an owner who maintains it, or deprecate it with the procedure above.

## Checklist

After a deprecation:

- [ ] The replacement is proven in production and covers the critical uses
- [ ] Usage of the old path was measured before, during and at zero after
- [ ] A migration guide exists with concrete steps and examples
- [ ] Consumers were migrated with tooling or direct help, not only an announcement
- [ ] Old code, tests, docs, configuration and flags are removed
- [ ] No references remain in the codebase
- [ ] The deprecation notices are removed

After a schema change:

- [ ] It shipped in additive phases, not one in-place edit
- [ ] Old and new code were both valid against the schema at every step
- [ ] Each migration has a down path that was run
- [ ] Backfills ran in throttled batches
- [ ] The destructive step shipped alone, after no code referenced the old shape
