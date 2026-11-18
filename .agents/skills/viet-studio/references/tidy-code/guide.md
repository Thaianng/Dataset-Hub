# Tidy code

A good cleanup leaves the program doing exactly what it did before, with less code to read, and arrives as a short series of commits that each do one kind of thing and can each be reverted alone. The usual ways it goes wrong: something that looked unused is deleted, and it was loaded by name from a config file or a framework; a rename, a reformat and a small behaviour fix land in one diff that nobody can review; a test is edited until it passes; or the pass has no boundary and turns into a rewrite.

This skill owns cleanup as a task: scope, safety net, evidence, order, verification, hand-over. The small rewrites inside one function (guard clauses, lookup tables, naming, and the rewrites that look safe and are not) are catalogued in the `review-deep` skill, in its simplification patterns reference. Use that catalogue at step 4, row 5. It is not repeated here.

## Workflow

### 1. Set the scope and the stop conditions

Write the scope down before reading much code. When the request is vague ("code rối quá", "dọn dẹp giúp"), show it to the user and wait for a yes, because the two of you may mean different folders.

```
Target:  src/billing/ (invoice.ts is 1,400 lines; three copies of the tax rounding)
In:      dead exports, the duplicated rounding, splitting invoice.ts
Out:     the REST handlers, the database schema, everything under src/legacy/
Budget:  one pass, about 300 hand-edited lines; the rest goes on a follow-up list
```

- One pass has one theme and a size a reviewer can read in one sitting: about 300 hand-edited lines or about 10 files. Tool-generated changes (a rename, a file move) may be larger, but each goes alone in its own commit. When the candidates exceed the budget, finish the pass and list the rest. Do not grow the pass.
- A cleanup changes no behaviour. Behaviour is everything a caller or operator can observe: return values, error types and messages, side effects and their order, log lines that something parses, exit codes, exported names, file formats, and timing where callers rely on it.
- If you find a bug, a missing check or a wrong default while tidying, write it down and leave the code as it is. A fix hidden inside a diff labelled "refactor" gets skimmed in review and cannot be reverted on its own. Bugs go to `root-cause`.
- Stay inside the target. Note what you see elsewhere for the follow-up list.

Do not tidy in these situations. Say which one applies and stop, or do the prerequisite first.

| Situation | Why | Do this |
|---|---|---|
| No tests cover the area and its behaviour cannot be characterised (no runnable entry point, output depends on a service you cannot call) | Nothing can show the result is the same | Limit the pass to deletions a compiler or tool proves, or ask the user |
| The code is about to be deleted or rewritten | The effort is thrown away | Skip it |
| A hot path with no benchmark | A cleaner version can be slower, and nobody notices before production | Get a benchmark first, or leave it |
| You do not yet understand why the code looks the way it does | An odd shape often records a past incident or a platform quirk | Read the history (`git log -L 40,80:path/to/file`), ask, or leave it |
| The thing is a public interface (published package export, HTTP endpoint, database column, CLI flag, event name, config key) | Its consumers live outside the repository, where no search reaches | Use `api-contracts` |
| Someone has unfinished work in the same files | The cleanup will conflict with it | Check open branches and `git log --since="2 weeks ago" -- path`, then wait or pick another area |

### 2. Build the safety net before the first edit

1. Start from a clean tree. `git status --short` should print nothing. If it does not, ask the user to commit or stash their work, so every later diff contains only cleanup.
2. Find the repository's own check commands. Look in `package.json` scripts, a `Makefile` or `justfile`, `pyproject.toml`, `tox.ini`, and the CI workflow files, which show what actually gates a merge. You want up to four: tests, type check, lint, build.
3. Run each one and record the baseline: the command, the exit code, the counts (tests passed, failed and skipped; warnings), and the time. Keep the full output in a folder outside the repository, such as one made with `mktemp -d`, to compare against at step 5.
4. If the baseline is red, record exactly which tests fail. Continue only if those failures are outside the target, and expect the same set to fail afterwards. Failures inside the target mean something is broken: stop and use `root-cause`.
5. Check that the tests can see the target. Break one line in it on purpose (invert a condition, return early), run the tests, then restore the file. If the suite stays green, there is a hole in the net at that spot.
6. Where the net has a hole, pin the behaviour before cleaning. Either write characterisation tests, which assert what the code does today even where that looks wrong (see `test-first`), or record a snapshot by running the real entry point on fixed inputs and saving the output:

```bash
before=$(mktemp -d)
for f in fixtures/*.json; do
  node bin/report.js "$f" > "$before/$(basename "$f").out" 2>&1
  echo "exit=$?" >> "$before/$(basename "$f").out"
done
```

Fix or strip what varies between runs (clock, random seed, ordering of unordered output), or the later diff will be noise. Characterisation tests go in their own commit before any cleanup commit, since they have to pass on the old code.

7. If bundle size, startup time or a benchmark matters for the target, measure it now. A number taken after the cleanup has nothing to be compared with.

### 3. Find candidates with evidence

"This looks unused" is a hypothesis. A thing is dead only when a tool report, a search of the whole repository and the manual checks below all agree.

1. Run the detectors for the ecosystem. Read `references/finding-dead-code.md` for the commands, what each tool cannot see, and the false-positive checklist. In short: knip for JS and TS; vulture, ruff and deptry for Python; staticcheck and `go mod tidy` for Go; compiler warnings and cargo-machete for Rust.
2. For each candidate, search the whole repository, not only the source folder: tests, scripts, CI files, docs, templates and config all count.

```bash
git grep -n -w 'formatLegacyDate'      # the exact name
git grep -n -i 'legacydate'            # a fragment, because names get built from strings
git log -S'formatLegacyDate' --oneline # when the last caller went away
```

3. Walk the uses that no import shows:
   - dynamic `import()` or `require` with a computed path, and plugin folders loaded by glob
   - reflection, lookup by attribute name, decorators that register, dependency injection, serialisation by class name
   - names built from strings (`handlers['on' + event]`) and helpers called from templates
   - the public API of a library, whose callers are in other repositories
   - files named in config: `package.json` (`main`, `bin`, `exports`, scripts), bundler entries, the Dockerfile, CI workflows, cron and process files
   - framework conventions: route and page files, migrations, management commands, `conftest.py`, anything found by its file name
   - CLI entry points and scripts that people run by hand
   - test fixtures and helpers. Code used only by tests is dead only when those tests are dead too.
4. Sort every candidate into a tier and act on the tier:

| Tier | Evidence | Action |
|---|---|---|
| Proven dead | Reported by a tool, the search finds only its definition and its own tests, and no item in the list above applies | Delete in this pass |
| Probably dead | The search is clean, but one item cannot be ruled out (a public export, dynamic loading nearby, a consumer outside the repository) | List it with the open question and ask. Do not delete |
| Alive but messy | Has callers | Candidate for the later moves |

Collect the other candidates with a number each: duplicated blocks, oversized files, stale markers (old TODOs, commented-out code, debug logging), and flags that have one value everywhere. A flag counts as stale only after the user confirms its value in every environment, because the flag service knows that and the repository does not.

For JS and TS projects, `node scripts/cleanup-candidates.mjs path/to/project` gives a first list without installing anything. It reports (a) files that no other file imports by a relative path, with how many other files mention the file's name at all, and (b) the largest source files by line count, for any common language. It also names files that load modules by a computed path, and it counts test, spec and story files without listing them, since their runner loads them by name pattern. It reads imports with regular expressions and resolves relative specifiers only, so it cannot see path aliases, workspace package imports, framework conventions or consumers outside the folder, and it knows nothing about unused exports inside a file. Treat every line as a candidate for steps 2 to 4, never as a verdict. `--top 30` changes the length of the size list and `--json` gives machine output.

### 4. Make the moves, lowest risk first

Work down this table. The early rows cannot change behaviour if the evidence was right, and they shrink what the later rows have to touch.

| Order | Move | Check after it |
|---|---|---|
| 1 | Delete proven-dead code, with its tests, docs and config entries | Type check and build, then tests. Rerun the detector, since a deletion often orphans a helper |
| 2 | Remove unused dependencies with the package manager, so the lockfile follows | Clean install from the lockfile, build, tests |
| 3 | Remove stale markers: commented-out code, debug logging, resolved TODOs, the dead branch of a confirmed flag | Tests, and a look at the logs or output an operator relies on |
| 4 | Mechanical renames and file moves, done by a tool | Type check, tests, and no match left for the old name |
| 5 | Extract and inline inside a file, using the `review-deep` catalogue | Tests after each one |
| 6 | Merge duplicates | Tests of every former copy, unedited |
| 7 | Split oversized files | Build, tests, and an import-cycle check |
| 8 | Structural changes: module boundaries, direction of dependencies, migrating callers off a deprecated internal function | Tests per batch of callers |

Read `references/refactoring-moves.md` before any move in rows 4 to 8. It has the numbered procedure for each: renaming across a codebase, moving a module, splitting a file, extracting a module from a tangle, replacing a deprecated function in steps, and collapsing duplicates.

Rules for every move:

- One kind of move per commit, and the checks from step 2 after each. A failure then points at one kind of edit.
- When a step goes red, go back to the last green state (`git restore .` for uncommitted work) and redo the step smaller. Debugging forward inside a cleanup is how behaviour changes creep in.
- Use the tooling for mechanical work: the language server's rename, a codemod, the package manager's remove command. Hand-editing forty call sites is where typos enter. Past about 500 mechanical lines, write a script and review the script and a sample of its output.
- Move first, edit second. A file moved unchanged keeps its history, and `git diff --color-moved` then shows that nothing else was touched.
- Do not reformat files you are not otherwise changing, and do not let a formatter run across the repository. Reformatting buries the real change and rewrites `git blame`.
- Tests may change only as a mechanical consequence of a move: an import path, a renamed identifier, a test deleted together with the dead code it tested. Assertions and expected values stay as they are. If an assertion has to change for the suite to pass, behaviour changed, so revert the move.
- Ask once whether to commit as you go. If yes, work on a branch and commit after each green step. If no, keep each kind of move as its own step with the checks in between, and list the proposed commit split in the report. Push and open a PR only on request.

### 5. Verify

1. Rerun every baseline command exactly as recorded. Compare with the baseline: same exit codes, no new failures, no new skips, no new warnings. The passed count may drop only by the tests deleted with dead code, and you can name each of them.
2. Show that no test was bent: `git diff --stat main...HEAD -- '*test*' '*spec*' tests/` (use the real base branch and test paths), then read every test hunk against the rule in step 4.
3. Compare the public surface. Dump the exported names of the package or module before and after and diff the two lists. The diff is empty unless the scope named an export for removal. `references/refactoring-moves.md` has commands per language.
4. Rerun the snapshot from step 2 into a second folder and run `diff -r` on the two. Any difference is a behaviour change until explained.
5. After removing dependencies, delete the installed packages, install from the lockfile, build and test. This catches code that was relying on a package another dependency happened to bring in.
6. Where it was measured in step 2, measure bundle size, startup or the benchmark again and report both numbers. Slower beyond run-to-run noise on a hot path means that move is reverted.
7. Start the real program once if there is one (the CLI with `--help`, the server until it listens). Tests do not load files that only config points to.
8. Read the full diff from the base once. Every hunk belongs to a named move. Anything else comes out.

### 6. Hand over

Report in this shape. It is short because the reader wants to know what is gone, what is risky and what to decide.

```
Scope:        src/billing/, dead code and the invoice.ts split. No behaviour change intended.
Baseline:     npm test 412 passed; tsc clean; eslint 0 errors, 14 warnings; build ok
After:        npm test 409 passed (3 tests deleted with formatLegacyDate); tsc clean;
              eslint 0 errors, 9 warnings; build ok; snapshot diff empty
Removed:      formatLegacyDate() and its tests; src/billing/old-export.ts; dependency left-pad
Changed:      invoice.ts (1,400 lines) split into invoice/totals.ts, tax.ts and render.ts;
              three copies of the tax rounding now call roundTax()
Left:         exportCsv() has no caller here but is exported from the package entry.
              Needs your answer before it can go. src/legacy/ was out of scope.
Risk:         templates/ calls helpers by name. I searched it for every deleted name
              and found none, but did not render every template.
Not verified: whether /v1/export is still called in production
Found, not fixed: roundTax() rounds half down for negative amounts (looks like a bug)
Commits:      5, one per kind of move, each green on its own
```

Commit messages say which kind of move the commit is ("refactor: split invoice.ts into totals, tax and render", "chore: remove unused dependency left-pad"). Message format, PR size and release steps belong to `ship-safely`.

## Reference files

- `references/finding-dead-code.md`: detector commands for JS and TS, Python, Go and Rust, generic search recipes for any language, what each tool cannot see, and the false-positive checklist. Read it at step 3, before trusting or dismissing a tool's report.
- `references/refactoring-moves.md`: numbered procedures for the larger moves, each with the check that shows behaviour was preserved, plus the public-surface diff commands. Read it before any move in rows 4 to 8 of step 4.
- `scripts/cleanup-candidates.mjs`: first-pass list of unimported JS and TS files and of the largest source files. Node standard library only, read-only. Run it at step 3 when no detector is installed or as a cross-check on one.

## Done when

- The scope was written down, and the diff stays inside it.
- Baseline and final results of the repository's own test, type, lint and build commands are both in the report, and they match apart from deletions you can name.
- Every deleted item was reported by a tool or a search, passed the whole-repository search and the manual checks, and anything uncertain was listed and left in place.
- No assertion or expected value in a test changed, and the public surface diff is empty or matches what the scope allowed.
- Each kind of move is its own commit or its own listed step, with no reformatting of untouched files and no behaviour fix mixed in.
- The report names what was removed, what was left and why, what is risky, and what was not verified.
