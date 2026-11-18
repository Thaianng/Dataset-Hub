# Finding dead code and other cleanup candidates

Read this at step 3 of the workflow, before trusting or dismissing a detector's report.

## Contents

1. How to read any detector
2. JavaScript and TypeScript
3. Python
4. Go
5. Rust
6. Any language: search recipes
7. Stale markers: comments, debug logging, suppressions, flags
8. Duplication and size
9. False-positive checklist
10. What the tools miss in the other direction

## 1. How to read any detector

- A detector builds a graph from entry points it knows about and reports what the graph does not reach. Its answer is only as good as its list of entry points. The first thing to check on a surprising report is whether the tool knows about the file that really loads the code.
- Run the tool as it is, read the report, then configure the entry points. Do not start by adding ignore rules, because an ignore rule hides the next real finding too.
- Flags and output formats change between versions. Each command below was written from the tool's documented behaviour. Before relying on a flag, run the tool with `--help` and confirm it is there.
- Prefer running a tool once with `npx`, `uvx`, `go run` or `cargo install` to adding it to the project. Adding a dev dependency is a change the user did not ask for.
- A tool's automatic fix mode deletes without the manual checks in section 9. Use the report as a list of candidates and delete in small batches yourself.
- After each round of deletions, run the tool again. Removing a function often leaves its helper, its type or its dependency with no remaining user.

## 2. JavaScript and TypeScript

| Tool | Command | Finds | Cannot see |
|---|---|---|---|
| knip | `npx knip` | Unused files, unused exports and exported types, unused and unlisted dependencies, unused devDependencies | Entry points of frameworks it has no plugin for, names built from strings, consumers in other repositories |
| TypeScript compiler | `npx tsc --noEmit --noUnusedLocals --noUnusedParameters` | Unused local variables, imports, private members and parameters | Anything exported. An export with no importer is not reported |
| ESLint | The project's lint command, with `no-unused-vars` (or `@typescript-eslint/no-unused-vars` in TypeScript files) | Unused variables, imports and arguments inside a file | Unused exports, unused files |
| ts-prune | `npx ts-prune` | Exports that no file imports | Files, dependencies. It is in maintenance mode and its own README points to knip |
| depcheck | `npx depcheck` | Dependencies listed in `package.json` and never imported, and imports that are not listed | Packages used only from config or scripts, in many cases. Prefer knip where it runs, since it covers the same ground and more |

Using knip well:

- Run it from the directory that holds `package.json`. In a monorepo it reads the workspaces.
- `npx knip --production` limits the analysis to code reachable from production entry points and leaves tests and dev tooling out. Compare it with the default run: something reported only in production mode is used only by tests.
- `--include` narrows the report to some issue types, for example `npx knip --include files,dependencies` for the two safest kinds of deletion.
- When it reports a file that is clearly an entry point (a script run by hand, a worker, a route file), add that file to `entry` in `knip.json` and run again. The list usually shrinks a lot after the entry points are right.
- An export reported as unused may be used inside its own file. Then the fix is to drop the `export` keyword, which is a smaller and safer edit than deleting the code.

Checks before removing a JavaScript dependency:

```bash
git grep -n -F 'left-pad' -- . ':!package-lock.json' ':!pnpm-lock.yaml' ':!yarn.lock'
npm explain left-pad        # who depends on it; pnpm why and yarn why do the same
```

Look for the package name in these places, which import analysis misses:

- `package.json` scripts and CI files that call the package's binary
- config files that name plugins and presets as strings (Babel, ESLint, PostCSS, Jest, bundler config)
- `@types/*` packages, which the compiler needs although nothing imports them
- peer dependencies of another package you do use
- CSS and HTML that import from the package (`@import 'pkg/style.css'`)
- imports for side effects only (`import 'pkg/register'`), and polyfills
- drivers that another library loads by name (a database client behind an ORM, an image library behind a framework)

Remove it with the package manager (`npm uninstall`, `pnpm remove`, `yarn remove`) so the lockfile is updated, then prove it with a clean install: delete `node_modules`, run `npm ci` or the equivalent, build, test.

## 3. Python

| Tool | Command | Finds | Cannot see |
|---|---|---|---|
| vulture | `vulture src/ tests/ --min-confidence 80` | Unused functions, classes, variables, attributes, imports, unreachable code | Anything reached by name at run time. It reports a confidence per finding |
| ruff | `ruff check --select F401,F841 .` | F401 unused import, F841 unused local variable | Unused functions and classes |
| deptry | `deptry .` | DEP002 declared dependency never imported, DEP001 imported and not declared, DEP003 imported but only installed transitively | Packages used as commands or loaded as plugins |

Notes:

- Include the tests directory in the vulture run. Without it, everything used only by tests is reported, and with it you can tell "used only by tests" from "used by nothing" by running both ways.
- Vulture's confidence is about how sure it is that the name is unused given what it saw. Unreachable code and unused imports score high. Functions and classes score 60 percent, because Python can reach them by name. Start at 80 to get the safe ones, then lower it and treat the longer list as hypotheses.
- `ruff check --select F401 --fix .` removes unused imports. Read the diff: an import in an `__init__.py` is often a re-export, and an import can exist for its side effect (registering a model, a signal handler, a plugin).
- Vulture reports as unused many things a framework calls: route handlers behind a decorator, pytest fixtures (used by argument name), Django model fields, admin classes and management commands, Celery tasks, pydantic validators, Click commands, dunder methods, signal receivers. Check each against how the framework finds it.
- Names in strings do not appear as uses: `getattr(obj, name)`, `importlib.import_module(path)`, dotted paths in settings (`INSTALLED_APPS`, `MIDDLEWARE`, logging config), entry points in `pyproject.toml`, and `__all__`.

Before removing a Python dependency, also check: commands run from scripts and CI (`gunicorn`, `alembic`, `celery`), pytest and linter plugins that load themselves when installed, database drivers that an ORM imports by name, type stub packages (`types-*`), and packages whose import name differs from the distribution name. Remove with the project's tool (`uv remove`, `poetry remove`, or an edit to the requirements file), then install into a fresh virtual environment and run the tests.

Coverage is supporting evidence only. `coverage run -m pytest` followed by `coverage report -m` shows lines the tests never execute. That tells you where to search. It does not show the code is dead, since production may run what the tests do not.

## 4. Go

The compiler already rejects unused imports and unused local variables, so the candidates are at package level.

| Tool | Command | Finds | Cannot see |
|---|---|---|---|
| staticcheck | `staticcheck ./...` (check U1000) | Unexported functions, types, fields, constants and variables that nothing uses | Exported identifiers, which may have callers outside the module |
| deadcode | `go run golang.org/x/tools/cmd/deadcode@latest ./...` | Functions unreachable from any `main`, exported ones included | Calls made through reflection; code in a library with no `main` in the module. It has a flag to treat tests as entry points, see `-help` |
| go vet | `go vet ./...` | Suspicious constructs such as unreachable code and ignored results | Unused functions. It is not a dead-code detector |
| go mod | `go mod tidy`, then `git diff go.mod go.sum` | Module requirements nothing imports any more | Nothing relevant: it follows the real imports of every build configuration |

Notes:

- If the repository uses golangci-lint, its `unused` linter is the same U1000 check. Use the project's command.
- `go mod why -m example.com/some/module` explains why a module is still required.
- Build tags and platform files hide uses. A function used only in `_windows.go` looks dead on Linux. Run the detector once per tag set that the project builds (`GOOS=windows staticcheck ./...`, `staticcheck -tags integration ./...`).
- Uses the tools miss: `reflect` and method lookup by name, methods called from `text/template` and `html/template`, `//go:linkname`, `//go:embed` file patterns, cgo exports, `//go:generate` commands, and blank imports made for their `init` side effect (database drivers, codec registration). A blank import that looks unused usually is not.
- Tool dependencies kept alive by a `tools.go` file, or by `tool` lines in `go.mod` on newer Go versions, are there on purpose.

## 5. Rust

| Tool | Command | Finds | Cannot see |
|---|---|---|---|
| Compiler lints | `cargo check --all-targets` | `dead_code`, `unused_imports`, `unused_variables`, `unused_mut` warnings | `pub` items in a library crate; code under a `cfg` that is off in this build |
| clippy with a compiler lint | `cargo clippy --all-targets -- -W unreachable_pub` | Items marked `pub` that cannot be reached from outside the crate | Whether they are used. It only says the `pub` is wider than needed |
| cargo-machete | `cargo machete` | Dependencies in `Cargo.toml` that the source never names. Fast, text based | Crates used only through macros or renamed imports, so it has false positives |
| cargo-udeps | `cargo +nightly udeps --all-targets` | Unused dependencies, from a real build | Needs a nightly toolchain; one feature set per run |

Notes:

- First search for silenced warnings: `git grep -n -E 'allow\((dead_code|unused)'`. Each `#[allow(dead_code)]` is a candidate someone postponed.
- In a binary crate, narrowing `pub` to `pub(crate)` lets the `dead_code` lint see the item. That is how to find dead code hidden behind `pub`. In a library crate the same edit removes public API, which is out of scope here.
- Features and `cfg` hide uses. Check with the feature sets the project ships: `cargo check --all-targets --all-features`, then again with `--no-default-features`. An item unused in one configuration and used in another needs a matching `cfg` attribute. It does not need deleting.
- Uses the tools miss: items referenced only from macro expansions, `#[no_mangle]` and `extern "C"` functions called from other languages, items used only by `build.rs`, benches or examples, and dependencies listed only to switch on a feature of a transitive crate.
- `cargo tree -i some-crate` shows what depends on a crate. `cargo remove some-crate` edits `Cargo.toml`; follow it with `cargo check --all-targets --all-features` and the tests.

## 6. Any language: search recipes

These work everywhere and are the second half of the evidence for every candidate.

```bash
git grep -n -w 'formatLegacyDate'              # whole word, every tracked file
git grep -n -F 'billing/old-export'            # a path as a fixed string
git grep -n -i -E 'legacy[_-]?date'            # camelCase, snake_case and kebab-case at once
git grep -c -w 'formatLegacyDate'              # count of matches per file
rg -uu -n -w 'formatLegacyDate'                # also untracked, ignored and hidden files
git log -S'formatLegacyDate' --oneline         # commits that added or removed an occurrence
git log -1 --format='%ad %h %s' --date=short -- src/billing/old-export.ts   # last change to a file
```

- Search for the name, then for a distinctive fragment of it, then for the file's name without its extension. Config, templates and docs often hold only one of the three.
- A match in a comment or a doc is not a use, but it has to be cleaned up in the same commit as the deletion.
- `git log -S` gives the story: if the last caller was removed in a commit titled "remove old export flow", the deletion is easy to defend. If no caller ever existed, the code may be called from outside the repository.
- For a file, also search for its folder name, because folders get loaded by glob.
- What a search of this repository cannot answer: other repositories, a mobile client, infrastructure code, scheduled jobs defined in a console, and users of a published package. Ask the user about each that could apply. For an HTTP handler or a job, the access log or the job's run history is the evidence, and only the user can get it.

## 7. Stale markers: comments, debug logging, suppressions, flags

To-do comments:

```bash
git grep -n -E 'TODO|FIXME|HACK|XXX'
git blame -L 42,42 --date=short -- src/billing/invoice.ts   # how old is the one on line 42
```

Sort each one: done already (delete the comment), still true (leave it, or move it to the issue tracker if the user wants that), cannot tell (leave it and list it). A to-do comment is information. Deleting them to bring a count down throws that information away.

Commented-out code: delete it, since version control keeps the old text. Find it with `ruff check --select ERA .` in Python, or with a search for comment lines that start with a keyword:

```bash
git grep -n -E '^\s*(//|#)\s*(if|for|while|return|const|let|var|def|class|import|function)\b'
```

Keep commented examples that document usage, and keep any comment that says why a line is disabled when the reason still holds.

Debug logging:

```bash
git grep -n -E 'console\.(log|debug)\(|\bdebugger\b|\bpprint\(|\bdbg!\(|var_dump\('
```

Lint rules do the same job with fewer misses: `no-console` and `no-debugger` in ESLint, the `T20` rules in ruff, `clippy::dbg_macro` in Rust. Remove only what is clearly a leftover (a tagged debug line, a dump of a variable, "here"). Output a CLI prints on purpose and log lines that an operator, an alert or a log parser reads are behaviour, so they stay.

Unused suppressions: a suppression whose warning no longer fires is dead too. ESLint reports them with `--report-unused-disable-directives`, ruff with rule `RUF100`, mypy with `--warn-unused-ignores`, and TypeScript raises an error on an unused `@ts-expect-error` by itself.

Stale flags. A flag is stale when it has the same value in every environment and nobody plans to flip it. The repository cannot tell you that, so:

1. Find the definition and every read: `git grep -n -F 'new_invoice_flow'`. Include config files, environment files, infrastructure code and tests.
2. Ask the user for the flag's value in each environment, and whether it serves as an operational kill switch. A kill switch stays.
3. Keep the branch that runs today. Delete the other branch, the flag's definition and default, its config entries, and the tests that covered only the deleted branch.
4. Run the tests. Then run the dead-code detector again, because the deleted branch usually leaves helpers behind.
5. Report the flag's name and the value that was made permanent.

## 8. Duplication and size

- Copy and paste: `npx jscpd src/` reports duplicated blocks across many languages (thresholds are configurable, see `--help`). In Python, `pylint --disable=all --enable=duplicate-code src/` does the same.
- Largest files: `git ls-files '*.ts' '*.tsx' | xargs wc -l | sort -nr | head -20`, or the bundled script.
- Most often changed files: `git log --since='1 year ago' --name-only --format= | sort | uniq -c | sort -nr | head -20`. A file that is both large and often changed is the best candidate for a split. A large file nobody touches can wait.
- Long or complex functions: the linters have rules that can be switched on for one run from the command line without changing config, such as `max-lines-per-function` and `complexity` in ESLint, `C901` and `PLR0915` in ruff, and `clippy::too_many_lines` in Rust.

A duplicate reported by a tool is two blocks with the same text. Whether they are the same rule is a separate question, and it decides whether merging them is correct. Answer it before merging, at row 6 of the workflow.

## 9. False-positive checklist

Go through this for every candidate the tools report. One "yes" or "not sure" moves the candidate from "proven dead" to "probably dead".

| Question | Where to look |
|---|---|
| Is it loaded by a computed path or a glob? | `import(` and `require(` with a variable, `import.meta.glob`, `importlib`, plugin folders |
| Is it reached by reflection or by name? | `getattr`, `reflect`, decorators that register, dependency injection containers, serialisers that store class names |
| Is its name assembled from strings? | Search for a fragment of the name, and for the prefix or suffix on its own |
| Is it part of a library's public API? | The package entry file, `exports` in `package.json`, `__all__`, exported Go identifiers, `pub` items in a library crate |
| Is the file named in config? | `package.json`, bundler and test config, `tsconfig`, the Dockerfile, CI workflows, `Makefile`, cron and process definitions |
| Does a framework find it by convention? | Route and page folders, migrations, management commands, `conftest.py`, fixtures, templates, i18n files |
| Is it an entry point a person runs? | `bin/` and scripts folders, README instructions, runbooks |
| Is it used only by tests? | Compare a run that includes tests with one that excludes them. If the tests exist only for it, both go together |
| Is it used under another build configuration? | Build tags, platform files, Cargo features, environment-specific bundles |
| Is it called from a template, a stylesheet or markup? | Search templates and HTML for the name |
| Is it stored outside the code? | Job names in a queue, class paths in serialised data, handler names in a database table |
| Could another repository or a client use it? | Ask the user |

## 10. What the tools miss in the other direction

Detectors also call some dead code alive:

- A group of functions that only call each other. Each one has a caller, and none is reachable from an entry point. Graph-based tools (knip, deadcode) catch this. Per-file linters do not.
- Code whose only caller is its own test.
- An export used only inside its own module. It is alive, but the `export` is dead surface.
- Code behind a flag that is off everywhere, or behind a condition that can no longer be true (a removed enum value, a platform no longer supported).
- A dependency still imported by a file that is itself dead. Delete dead files first, then check dependencies.
- An old implementation kept "for reference" beside the new one, with a wrapper that still imports both.
