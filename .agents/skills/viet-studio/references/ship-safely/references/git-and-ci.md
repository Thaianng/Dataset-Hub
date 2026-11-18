# Git workflow, CI pipeline and releases

## Commits

### The save-point loop

```
change one thing -> run the tests -> pass: commit and continue
                                  -> fail: fix, or reset to the last commit and rethink
```

You never lose more than one increment. Committing only "when the feature is done" produces one commit that cannot be reviewed, bisected or partially reverted.

### Message format

```
<type>: <summary in the imperative, under about 70 characters>

<body: why this change, what it does not do, anything surprising>
```

| Type | For |
|---|---|
| `feat` | New behavior |
| `fix` | Bug fix |
| `refactor` | Structure change with no behavior change |
| `test` | Tests only |
| `docs` | Documentation only |
| `chore` | Tooling, dependencies, configuration |

Match the repository's existing convention if it has one; consistency in the log matters more than this particular list.

| Weak | Better |
|---|---|
| `update auth.ts` | `feat: validate email format at registration` |
| `fix bug` | `fix: stop duplicate tasks on double-click of Create` |
| `refactor validation and add phone field` | Two commits: `refactor: extract validation helpers` then `feat: add phone number to registration` |

### Splitting a messy working tree

1. `git status` and `git diff` to list what changed and why.
2. Group the hunks by purpose: mechanical (format, rename, move), refactor, behavior, tests, docs.
3. Stage one group at a time (`git add -p` when a file holds several groups).
4. Run the tests on what is staged before each commit; a commit that does not pass on its own breaks bisect.
5. Order them so each builds on the last: mechanical first, behavior last.

### What belongs in the repository

- Commit lockfiles and generated files the project expects to be versioned (migrations, for example).
- Do not commit build output, dependency directories, environment files with real values, key material or personal editor settings.
- `.gitignore` covers at least: `node_modules/`, `dist/`, build caches, `.env`, `.env.local`, `.env.*.local`, `*.pem`, `*.key`.
- Commit `.env.example` with placeholder values so setup is discoverable.

## Branches

```
main                        always deployable
  feature/task-creation     one purpose per branch
  fix/duplicate-tasks
  chore/update-deps
```

- Branch from the main branch; merge back within one to three days; delete after merge.
- Long-lived development branches hide cost: they diverge, conflict and delay integration. A release branch is acceptable when a release must be stabilized while main moves on.
- Incomplete work merges behind a flag instead of waiting on a branch.
- For parallel streams of work, use worktrees so each branch has its own directory and nothing needs stashing:

```bash
git worktree add ../project-task-creation feature/task-creation
git worktree remove ../project-task-creation   # when merged
```

### Finding a regression with history

```bash
git bisect start
git bisect bad HEAD
git bisect good <last-known-good>
# test at each step, then mark: git bisect good | git bisect bad
git bisect reset
```

Bisect only works if each commit builds and passes, which is the practical reason for atomic commits. For the debugging method itself, use `root-cause`.

## Pull requests

- One purpose. If the description needs "and also", split.
- Target about 100 changed lines, accept about 300 for one logical change, split anything near 1000.
- Ways to split: by layer (schema, API, UI), by vertical slice (one thin path through all layers), mechanical before meaningful, or behind a flag so partial work can merge.
- The description states what changed, what was deliberately left alone, and what the reviewer should check.
- Required before merge: CI green, at least one approval, the branch up to date with main.

## CI pipeline

### Gate order

| Order | Gate | Typical command | Catches |
|---|---|---|---|
| 1 | Lint and format | `npm run lint` | Style, obvious mistakes |
| 2 | Type check | `npx tsc --noEmit` | Contract violations |
| 3 | Unit tests | `npm test` | Logic errors |
| 4 | Build | `npm run build` | Bundling and config errors |
| 5 | Integration tests | `npm run test:integration` | Wiring with database and services |
| 6 | End-to-end | `npx playwright test` | Broken user flows |
| 7 | Dependency audit | `npm audit --audit-level=high` | Known vulnerable packages |
| 8 | Bundle size | project budget check | Size regressions |

Cheap checks run first so most failures cost seconds. Substitute the project's own commands; do not add a tool only to fill a row.

### Rules

- Run on every pull request and every push to the main branch.
- Install with the frozen-lockfile command for the project's package manager (`npm ci`, `pnpm install --frozen-lockfile`, `yarn install --immutable`), so CI tests exactly what is locked and never rewrites the lockfile.
- Failures block merge through required status checks.
- Services such as a test database start with health checks so tests do not race the container.
- On end-to-end failure, upload the report and traces as an artifact; a red check with no evidence wastes a run.
- Pass user-controlled workflow inputs through environment variables, never interpolate them into a shell script, or the input becomes shell injection.

### Environment files and secrets

| File or store | Committed | Holds |
|---|---|---|
| `.env.example` | Yes | Variable names with placeholders |
| `.env`, `.env.local` | No | Local values |
| `.env.test` | Yes, if it has no real secrets | Test configuration |
| CI secret store | n/a | CI-only credentials |
| Deployment platform or vault | n/a | Production secrets |

CI never holds production secrets.

### Speeding up a slow pipeline

Apply in this order once the pipeline passes 10 minutes; each step is cheaper and higher impact than the next:

1. Cache the package manager's download cache (not `node_modules`).
2. Run lint, type check, tests and build as parallel jobs.
3. Use path filters to skip unrelated jobs, for example end-to-end on a docs-only change.
4. Shard the test suite across runners with a matrix.
5. Move slow, low-signal tests off the merge path to a schedule.
6. Use larger runners for CPU-bound builds.

### When CI fails

| Failure | First move |
|---|---|
| Lint | Run the fixer locally, commit |
| Types | Read the first error location; later errors are often consequences |
| Test | Reproduce locally with the same command and seed, then follow `root-cause` |
| Build | Check configuration and dependency changes in the diff |
| Flaky | Treat it as a real defect in the test or the code; quarantine with a ticket and an owner, not with a retry |

Paste the exact failing output into the fix request or commit body. Do not push speculative fixes to see what CI says.

### Keeping the main branch green

- Someone is responsible for a broken main at any moment. Their job is to fix or revert quickly, not to find who caused it. Without a named owner, everyone assumes someone else is on it.
- Reverting first and investigating second is the normal move.
- Automate dependency updates with a weekly schedule and a cap on open PRs (five is workable), so updates arrive as small reviewable changes instead of a yearly migration.

## Releases and versioning

Commits track change for the authors. A version tracks it for consumers. As soon as anything else depends on the code, "latest on main" stops answering "what am I running and is it safe to upgrade".

### Semantic versions

| Part | Bump when | Consumer action |
|---|---|---|
| MAJOR | A consumer must change their code | Read the migration note |
| MINOR | New backward-compatible functionality | Safe to upgrade |
| PATCH | Backward-compatible fix | Safe to upgrade |

The number is a promise. A "patch" that changes behavior consumers relied on is a major change in disguise. When unsure whether a change is breaking, assume it is; an unexpected major costs less than a broken consumer.

### Tags

```bash
git tag -a v1.4.0 -m "Release 1.4.0"
git push origin v1.4.0
```

A release is an immutable point in history. Derive the version from the tag in the build instead of editing it in several files, so the artifact, the tag and the changelog cannot disagree.

### Changelog

```markdown
## [1.4.0] - 2026-06-12
### Added
- Bulk task import from CSV
### Fixed
- Recurring task due dates drifting across time zones
### Deprecated
- `GET /v1/tasks/all`: use the paginated `GET /v1/tasks` (removal in 2.0)
```

- Newest first, grouped as Added, Changed, Fixed, Deprecated, Removed, Security.
- Each entry describes impact on the user, not the internal mechanism.
- Write the entry in the change that causes it. Reconstructing a changelog from commit messages at release time loses half the impact and buries the rest.
- Breaking changes carry a migration note and a deprecation window.

## Checklist

Every commit:

- [ ] One logical change; tests pass at this commit
- [ ] Message has a type, a summary and the reason
- [ ] No formatting-only changes mixed with behavior
- [ ] Staged diff read; no secrets, no build output

Every pipeline:

- [ ] Lint, types, tests, build and audit all present, cheapest first
- [ ] Runs on pull requests and on the main branch; failures block merge
- [ ] Frozen-lockfile install; secrets from the secret store
- [ ] Under 10 minutes for the merge path

Every release with consumers:

- [ ] Version bump matches the change
- [ ] Tagged, with the version derived from the tag
- [ ] Changelog entry grouped by impact
