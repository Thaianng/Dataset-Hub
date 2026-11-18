# Refactoring moves

Read this before any move in rows 4 to 8 of the workflow's order table. Each procedure is a list of numbered steps and ends with the check that shows the move preserved behaviour. The small rewrites inside one function are not here. They are in the simplification catalogue of the `review-deep` skill.

## Contents

1. Rules shared by every move
2. Checks that show a move preserved behaviour
3. Rename across a codebase
4. Move a module
5. Split a large file
6. Extract a module from a tangle
7. Replace a deprecated internal function in steps
8. Collapse duplicated implementations
9. Traps that turn a move into a behaviour change

## 1. Rules shared by every move

- Start green. Run the baseline commands before the move, so that a failure afterwards belongs to the move.
- One move per commit. A rename and a split in the same commit cannot be reviewed or reverted apart.
- Let a tool do the mechanical part and review its diff. Do by hand only what needs judgment.
- Move code without editing it. Change the moved code in a later commit. A diff that both moves and edits hides the edit.
- Leave a forwarding stub when a move would otherwise touch many callers at once: the old name or path re-exports the new one, callers move in batches, and the stub goes last.
- If a step needs an assertion or an expected value in a test to change, stop. That is a behaviour change, and it does not belong in this pass.
- When the suite goes red, return to the last green commit and take a smaller step.

## 2. Checks that show a move preserved behaviour

Use the ones that apply. Each procedure below names which.

Tests unedited. The baseline commands pass, and the only test changes are import paths and renamed identifiers:

```bash
git diff --stat main...HEAD -- '*test*' '*spec*' tests/
```

Moved lines are unchanged. Git can colour lines that only moved differently from lines that changed:

```bash
git diff --color-moved=dimmed-zebra main...HEAD     # moved blocks are dimmed, real edits stand out
git show --stat -M HEAD                             # a pure file move shows as "rename old => new (100%)"
```

The public surface is the same. Write the exported names to a file before and after, then diff the two files.

| Language | One way to list the surface |
|---|---|
| TypeScript | `npx tsc --declaration --emitDeclarationOnly --outDir "$before"` on the base, the same into `"$after"` at the end, then `diff -r "$before" "$after"`. Add `--noEmit false` when the config sets `noEmit` |
| JavaScript (ES modules) | `node -e "import('./src/index.js').then(m => console.log(Object.keys(m).sort().join('\n')))"`. This loads the module, so use it only where importing has no side effects |
| Python | `python -c "import pkg; print('\n'.join(sorted(n for n in dir(pkg) if not n.startswith('_'))))"`, and compare `__all__` where it is defined |
| Go | `go doc -all ./billing > "$before/billing.txt"` per package. The `apidiff` tool from `golang.org/x/exp` compares two versions of a package (see its `-help`) |
| Rust | `cargo public-api` lists a library's public items and `cargo semver-checks` compares against a released version. Both are separate installs; read their `--help` |

Recorded output is identical. Run the snapshot taken with the safety net again and compare with `diff -r`.

No name is left behind:

```bash
git grep -n -w 'OldName'            # expect no output
git grep -n -F 'old/module/path'    # expect no output
```

## 3. Rename across a codebase

Use for a function, type, variable, file or concept that has the wrong name or several names.

1. Decide the new name from the vocabulary the project already uses. Check that it is free: `git grep -n -w 'NewName'` should print nothing, or the rename will merge two different things.
2. List the forms the old name takes: `invoiceTotal`, `invoice_total`, `invoice-total`, `INVOICE_TOTAL`, `InvoiceTotal`, and its plural. `git grep -n -i -E 'invoice[_-]?total'` shows them all.
3. Sort each occurrence into code identifiers and external names. External names are JSON keys, database columns, environment variables, URL paths, event names, CSS classes that other files select on, translation keys, log fields, and file names in a folder a framework routes from. Renaming an external name changes behaviour. Leave those alone and say so in the report.
4. Rename the code identifiers with a tool that understands the language:
   - TypeScript and JavaScript: the language server's rename (the editor command "Rename Symbol"), which follows imports and re-exports. For a scripted rename, write a codemod with ts-morph or jscodeshift, or use a structural search tool such as ast-grep.
   - Python: the language server's rename, or the rope library. For a scripted rename, a codemod with libcst.
   - Go: `gopls rename -w path/to/file.go:42:6 NewName` renames the identifier at that line and column across the module. `gofmt -r 'OldName -> NewName' -w .` is a syntactic rewrite that does not check types, so read its diff with more care.
   - Rust: rust-analyzer's rename in the editor. The compiler then lists whatever it missed.
   - No tool available: `git grep -l -w 'OldName' | xargs perl -pi -e 's/\bOldName\b/NewName/g'`, then read the whole diff, because a text replace also hits strings and comments.
5. Fix what the tool does not touch: strings that name the identifier (mocks that patch by dotted path or module path, dependency-injection tokens), comments, docs, and config.
6. For a file rename use `git mv`. For a rename that changes only letter case, go through a temporary name (`git mv Invoice.ts tmp.ts`, then `git mv tmp.ts invoice.ts`), because a case-insensitive file system treats the two names as one file.
7. Commit the rename alone. A large mechanical commit can be listed in a `.git-blame-ignore-revs` file so blame skips it. Suggest that to the user; do not add the file unasked.

Check: type check and build pass; tests pass with only identifier and import-path edits; `git grep -n -i` for each old form returns only the external names you chose to keep; the public surface diff shows the rename and nothing else, or is empty for a private name.

## 4. Move a module

Use for a file or folder that lives in the wrong place.

1. List who imports it: `git grep -n -F 'billing/old-export'`, plus the path-alias form if the project has aliases. Include config, test mocks that name the module path as a string, and docs.
2. Check that the path is not itself behaviour. In file-based routing the path is the URL. A migration, a plugin or a job may be discovered by its location. A Python logger named from `__name__` changes its name with the move, which matters if log filters or alerts match on it. If any of these apply, the move is a behaviour change: stop.
3. Move with `git mv` and change nothing inside the file except its own relative imports, which have to follow the new location.
4. Update the importers. An editor's "move file" updates TypeScript and Python imports. Otherwise replace the path in the files from step 1.
5. If there are more importers than fit in one reviewable commit, leave a stub at the old path that re-exports everything from the new one, migrate importers in batches, and delete the stub in the last commit.
6. Run the type check, build and tests. Start the program once, since a config file may hold the old path.

Check: `git show --stat -M` reports the file as a rename at or near 100 percent; the old path has no match in `git grep`; the tests pass with only import-path edits; the program starts.

## 5. Split a large file

Use when a file holds several responsibilities and its size hides them. Line count alone is a weak reason. A long file with one job, such as a table of constants, is fine.

1. Read the file's top-level items and group them by what they work on. A group is a set of functions that call each other and share the same data. Write the groups down with a proposed file name each. Two to four groups is typical. If no grouping appears, the problem is tangled logic, and a split will only spread it across files.
2. Look for module-level state and code that runs at import time (registrations, caches, singletons, top-level calls). These decide the order of the split, because moving them changes when they run. Leave them in the original file at first.
3. Move one group to its new file with cut and paste, no edits. Add the imports the group needs. Keep the original file exporting the same names by re-exporting the moved ones, so that no importer changes yet.
4. Run type check, build and tests. Commit. Repeat steps 3 and 4 per group.
5. Check for import cycles, which a split creates when two groups call each other. In JavaScript and TypeScript, `npx madge --circular src/` reports cycles (see its `--help` for TypeScript options). In Python a cycle shows up as an `ImportError` or a partially initialised module when you import each new module on its own, and `pylint --disable=all --enable=cyclic-import src/` searches for them. Go refuses to compile an import cycle between packages. Fix a cycle by moving the shared piece into a third file that both import. Do not fix it with a late or lazy import.
6. In a separate commit, point importers at the new files and remove the re-exports from the original. Skip this step when the original file is a package's public entry, because its exports are the public surface.
7. Names that were private to the file and are now shared between the new files have become exported. Keep them out of the package's entry file so the public surface does not grow.

Check: `git diff --color-moved` shows the function bodies as moved, not edited; tests pass unedited after every commit; no import cycles; the public surface diff is empty; in a bundled front end, compare the bundle size, since a re-export file can stop the bundler from dropping unused code.

## 6. Extract a module from a tangle

Use when a piece of functionality is spread over several files that all import each other, and it should become one module with a small interface.

1. State the module's job in one sentence and list the functions the rest of the code will call on it. If that list cannot be written, the boundary is not clear yet. Stop and report what you found.
2. Map the dependencies among the files involved: for each, what it imports and what imports it. `git grep -n -E "from '\./|require\('\./" -- src/billing` gives the raw edges in JavaScript, and a tool such as madge can draw them.
3. Mark the edges that point the wrong way: places where the future module would import from its own callers. Each has to be cut before anything moves. The usual cuts are to move a shared type or constant down into the module, to pass a value or a callback in as an argument, and to move a helper that both sides use into a leaf file.
4. Cut one wrong-way edge per commit, with tests after each. Nothing has moved yet.
5. Create the module's folder with an entry file. Move the pieces in, leaves first (the ones that depend on nothing else in the tangle), one small group per commit, with the old locations re-exporting what moved.
6. Switch callers to the entry file in batches. Then delete the re-exports.
7. Export from the entry file only what step 1 listed. Add a rule that keeps the boundary, since an unguarded boundary erodes: `no-restricted-imports` with a pattern in ESLint, an `internal/` directory in Go, `pub(crate)` in Rust, an import-linter contract in Python.

Check: tests pass unedited at every commit; no import cycles; code outside the module imports only its entry file (`git grep` for deeper paths returns nothing); the public surface of the whole package is unchanged.

## 7. Replace a deprecated internal function in steps

Use to move callers from an old internal function, class or module to its replacement. If the old thing is public (a published export, an HTTP endpoint, a database column), stop: retiring a public interface belongs to the `api-contracts` skill.

1. Write down every difference between old and new: argument order and defaults, handling of null and empty input, return shape, error types, synchronous or asynchronous, side effects. These differences are where the migration can change behaviour.
2. Make sure the new function exists and is tested. If it is missing or untested, building it is feature work for another change.
3. Make the old function a thin adapter over the new one that keeps the old semantics exactly (step 1's list says what the adapter has to translate). Now there is one implementation. Tests of the old function have to pass unedited.
4. Mark the old function as deprecated in the way the language surfaces to callers: a `@deprecated` JSDoc tag, `warnings.warn(..., DeprecationWarning)` in Python, a comment paragraph starting with `Deprecated:` in Go, the `#[deprecated]` attribute in Rust. Say what to use instead.
5. Stop new callers from appearing: `no-restricted-imports` or `@typescript-eslint/no-deprecated` in ESLint, the banned-api rule `TID251` in ruff, check SA1019 in staticcheck. The Rust compiler warns by default.
6. Count the callers, so progress can be reported: `git grep -c -w 'oldFunction' | awk -F: '{n += $2} END {print n}'`.
7. Migrate callers in batches of one folder or about 10 to 20 call sites, one commit per batch, tests after each. At each call site apply the translation from step 1 explicitly. If a call site depends on a difference in a way you cannot translate mechanically, leave it on the old function and list it.
8. When the count reaches zero (apart from the definition and its own tests), delete the old function, its tests, the deprecation notice and the lint rule from step 5. If callers remain, the old function stays and the report names them.

Check: the suite passes unedited after every batch; the caller count fell to zero or the remainder is listed; after deletion, `git grep -n -w 'oldFunction'` prints nothing.

## 8. Collapse duplicated implementations

Use when two or more blocks or functions do the same job.

1. Show they are the same rule, and not just the same text today. Diff them (`diff <(sed -n '10,40p' a.ts) <(sed -n '55,85p' b.ts)`) and list every difference: a constant, a rounding mode, a null check, an extra side effect. Ask what each copy is for. Two rules that coincide (tax rounding and discount rounding) will diverge later, and a shared helper would then grow a flag. Leave those separate and note it.
2. For each difference, decide whether it is intended or drift. This needs the history (`git log -L` on each copy) or the user. If you cannot tell, the copies stay.
3. Make sure every copy is covered by tests through its callers. Where it is not, add characterisation tests first, or run each copy on the same set of inputs (including empty, boundary and invalid ones) and record the outputs.
4. Pick the survivor: the copy with the best tests and the most callers, in the place the project keeps shared code. If no copy can serve every caller as it is, write the shared function with the intended differences as explicit parameters. Do not use a boolean flag for this.
5. Replace one copy at a time with a call to the survivor. Run the tests of that copy's callers after each replacement. One commit per copy.
6. Delete what is now unused, and run the dead-code detector once more.

Check: the tests that covered each former copy pass unedited; the recorded outputs from step 3 are identical; the differences listed in step 1 are each either preserved by a parameter or reported as drift the user agreed to remove.

## 9. Traps that turn a move into a behaviour change

| Move | What changes without warning |
|---|---|
| Renaming a class, function or module | Names stored outside the code: serialised class paths, job and task names in a queue, logger names, metric names, error-tracker grouping, snapshot files |
| Renaming or moving something tests mock by string | The mock stops applying and the test may still pass against the real thing. Search for the old dotted path or module path in test files |
| Moving a file under file-based routing | The URL or command name changes |
| Splitting a file that has import-time side effects | Registration order changes, or the side effect runs twice or never |
| Adding a re-export file | Bundlers may keep code they used to drop, and import cycles become easier to create |
| Changing a default export to a named one, or the reverse | Dynamic imports and lazy loaders that read `.default` break at run time |
| Merging two functions | The merged one has the stricter or looser validation of one copy, so one group of callers sees new errors or loses them |
| Narrowing visibility | Code generated at build time, or another package in the same repository, may have been using the item |
| Removing an "unused" parameter | Callers that pass arguments by position shift by one. Remove it at every call site in the same commit, with a tool |
| Reordering imports or statements "for tidiness" | Side-effect imports (polyfills, instrumentation, environment loading) have to run first and no longer do |
