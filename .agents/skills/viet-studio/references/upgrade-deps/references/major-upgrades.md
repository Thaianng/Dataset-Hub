# Major versions, runtime upgrades and replacements

Read this before any group in rows 4 to 6 of the order table in guide.md: a toolchain or runtime bump, a major version of a library or framework, or the replacement of a package. The safety net from step 2 of the workflow is assumed to exist already.

## Contents

- Decide whether to do it now
- 1. Turn the migration guide into a checklist
- 2. Find every usage
- 3. Choose an incremental path
- 4. Run old and new side by side
- 5. Codemods
- 6. Type-level breakage
- 7. Changes no compiler reports
- 8. Packages that move together
- Runtime upgrade: Node
- Runtime upgrade: Python
- Compiler, bundler and test runner
- Replacing an abandoned package
- When to stop and revert

## Decide whether to do it now

A major is worth doing when the current one is losing security support, when a needed feature or fix exists only in the new one, or when it blocks other upgrades (a plugin that requires it). It is worth waiting when:

- The `x.0.0` release is days old. The first patch releases fix what early adopters found, and plugins need time to publish compatible versions.
- A package that has to move with it has no compatible release yet. Check before starting: `npm view some-plugin peerDependencies` on its newest version.
- The area it touches has no safety net. Build the net first; that work stays valid whatever happens to the upgrade.

Say which of these applies and let the user decide. "Held back, with the reason" is a complete result.

## 1. Turn the migration guide into a checklist

Find the notes in this order: the migration or upgrade guide on the project's documentation site; `MIGRATION.md`, `UPGRADING.md` or `CHANGELOG.md` in the repository (`npm view name repository.url` gives the address); the release notes on the code host; and the changelog shipped inside the installed package, which needs no network. Read them for every major crossed, and for the last minors of the current major, which is where deprecations are announced.

Write one row per item. The table is the plan and later the evidence in the report.

| Item from the notes | Type | Search | Hits | Action |
|---|---|---|---|---|
| `createStore(reducer, enhancer)` removed, use `configureStore` | removed | `git grep -n -w createStore` | 3 files | rewrite per guide section 2 |
| `parse()` default for `strict` changed from false to true | default changed | `git grep -n -E 'parse\('` then read each call | 11 calls, 9 without the option | pass `strict: false` where input is user-written, test the rest |
| Minimum Node raised to 20 | requirement | version files, CI | Node 18 in CI | runtime upgrade first |
| `legacyMode` flag removed | removed | `git grep -n legacyMode` | none | not used |
| Dates serialised as ISO strings instead of timestamps | behaviour | usages of `toJSON`, API snapshot tests | 2 endpoints | check consumers, see `api-contracts` if the response shape changes |

Rules for the table:

- Every item gets a search, including the ones that look irrelevant. "Not used" is a result that took one command to prove.
- For a changed default, search for the calls that do not pass the option. Those are the ones whose behaviour changes silently.
- An item you do not understand is not skipped. Read the linked issue or pull request, or the code diff between the two versions.
- If a change in your dependency alters what your own interface returns, that part is an interface change and goes through `api-contracts`.

## 2. Find every usage

The import surface first, as a counted list of distinct specifiers:

```bash
git grep -h -o -E "(from|import\(|require\() ?['\"]name(/[^'\"]*)?['\"]" -- src scripts \
  | sed -E "s/^(from|import\(|require\() ?//" | sort | uniq -c | sort -rn
```

A typical result is one line for the main entry and a tail of deep paths. Each deep path is a separate thing to check against the new version's `exports` map or file layout, and two spellings of the same module (an old path and its newer alias) are worth unifying before the upgrade, in their own commit.

Then the uses an import search does not show:

- configuration: bundler, test runner and linter config, `tsconfig` `types` and `paths`, plugin names given as strings
- commands: scripts in the manifest, CI workflow steps, Dockerfiles, git hooks
- type-only references such as `import('name').Thing` inside type positions
- your own wrapper modules that re-export the package, and everything that imports the wrapper
- files copied from the package into the project (decoders, workers, WebAssembly, fonts, styles). Compare them byte for byte with the package's copy before and after (`cmp public/x.wasm node_modules/name/dist/x.wasm`): identical now means they must be copied again after the upgrade
- strings in templates and documentation that name an API

For typed code the compiler is the most complete finder: after the new version and its types are installed, the type check lists every call that no longer fits. For untyped code, run the tests once with deprecation warnings turned into errors on the current version (`node --throw-deprecation`, `python -W error::DeprecationWarning`) to see which deprecated calls are reached.

## 3. Choose an incremental path

1. Go to the last minor of the current major first. It contains the deprecation warnings for the next major and still runs the old code. Clear every warning with the checks green, and commit. The major itself is then mostly deletions on the library's side.
2. Cross one major at a time when several lie between: 4 to 5, green, commit, then 5 to 6. A failure then belongs to one set of notes. Jump directly only when the guide says the direct path is supported.
3. Use opt-in flags where the library offers them. Many frameworks ship the next major's behaviour behind "future" flags or a strict mode in the current one. Turn on one flag at a time, each in its own commit.
4. Use a compatibility layer only as a bridge. A compat build or adapter package that keeps old APIs working lets the upgrade land before every call site is migrated. Record what still depends on it and remove it in a later pass, since compat layers are dropped in the following major.

## 4. Run old and new side by side

Where the ecosystem allows two versions at once, modules can migrate one at a time.

- npm, pnpm and yarn accept an alias: `npm install name-next@npm:name@5` installs version 5 under the second name, and code imports `name-next` until the migration ends, when the alias is removed and imports are renamed back. The lock report script lists the package under "more than one version" while both are present.
- Go does it natively: `example.com/mod` and `example.com/mod/v2` are different import paths.
- Cargo can rename: `name_v2 = { package = "name", version = "2" }`.
- A Python environment holds one version of a package. Side by side there means two environments, or the wrapper approach below.

Do not run two copies of anything that keeps shared state or is compared by identity: a UI framework, a rendering engine, a database client with a connection pool, a library whose objects are passed between modules. Objects from one copy fail `instanceof` checks in the other, registries and caches split in two, plugins bind to the canonical name only, and the bundle carries both. For those, migrate on a branch in one step, with the checklist doing the work.

Side by side in time works everywhere: before the upgrade, run the real entry point on fixed inputs and save the outputs; after it, run again and `diff -r` the two folders. This is the cheapest way to catch changed number formatting, ordering and serialisation.

## 5. Codemods

- Use the codemod the migration guide names. It encodes the authors' knowledge of the edge cases.
- Run it on a clean tree, one transform at a time, and commit each transform's output by itself. Review the diff stat and a sample of the changes, then all of the files where the tool printed a warning or left a marker comment.
- A codemod runs code with access to the repository. Use the official one, pinned to a version, and read an unofficial one before running it.
- Run the formatter only on the files the codemod touched, so the commit shows the transform and not a reformat of the project.
- Codemods handle static patterns. Rerun the checklist searches afterwards for computed property names, re-exports and strings.
- For a rename the guide gives no tool for, past about twenty call sites write a small script or use a structural search tool, and review the script. Hand edits at that scale are where one call gets missed.

## 6. Type-level breakage

Count the errors by code before reading them one by one, since two or three causes usually account for most of them:

```bash
npx tsc --noEmit 2>&1 | grep -oE 'TS[0-9]+' | sort | uniq -c | sort -rn
```

| What the errors say | Cause | Fix |
|---|---|---|
| Wrong argument or return type at many call sites of one function | The signature changed | Change the calls as the guide says, or with the codemod |
| Cannot find a name or a module | A type was renamed or moved, or the `exports` map no longer allows a deep import | Import from the documented entry or subpath |
| Possibly null or undefined where it was not before | The types became more accurate | Handle the case. The old code had the gap; the old types hid it |
| Errors inside the library's own declaration files, or two versions of one type that do not match | The types package and the library are at different versions, or two copies of the types package are in the tree | Align the versions (`npm ls @types/name`), dedupe |
| Duplicate identifier between `@types/name` and `name` | The library now ships its own types | Remove the `@types` package |
| `require` of the package fails, or the default import is undefined | The new major is ESM-only, or its interop changed | Convert the importing file, use a dynamic `import()`, or stay on the last major that ships CommonJS and record why |
| A flood of one new error code after a compiler upgrade | A new check or a stricter default | Read the compiler's release notes; fix real errors; if the volume is too large for this pass, turn that one check off in the config with a dated note |

Rules:

- Fix the cause in the table. A cast to `any` or an ignore comment removes the error and keeps the mismatch, which then fails at run time with no message.
- If one narrow exception is unavoidable (the library's types are wrong and an issue is open upstream), use the form that expires: `@ts-expect-error` with the reason and the issue link fails the build once the error disappears, so it cannot outlive its cause. In Python, `# type: ignore[specific-code]` with the reason.
- Note whether `skipLibCheck` is on. With it on, conflicts between dependencies' declaration files are not reported, so "type check clean" says less than it seems to. Do not turn it on to get through an upgrade.

## 7. Changes no compiler reports

These are the rows of type "default changed" and "behaviour" in the checklist, and they need a test or a manual check each:

- defaults: timeouts, retries, strictness, encodings, time zones, rounding modes
- output shape: date and number formatting, key order, serialisation of null and undefined, error classes and messages that callers match on
- timing: a function that became asynchronous, events fired in a different order, batching
- units and conventions in graphics, geometry and numeric libraries: colour space, angle units, coordinate handedness, default precision
- stricter parsing that now rejects input the old version accepted

For numeric and calendar libraries, compare results on a fixed set of inputs before and after, to full precision. For anything rendered, take screenshots before and after at the same size (browser checks are in `test-first`). If the project has accuracy or golden-file checks, they are the gate for these packages, and a package pinned exactly next to such checks is pinned because of them.

## 8. Packages that move together

Move these in one commit, because any intermediate state is broken:

- a library and its types package
- a framework and its plugins, adapters and renderers that share its major
- a family released under one version number (`@scope/core`, `@scope/cli`, `@scope/plugin-x`)
- a test runner and the browser binaries or drivers it downloads (rerun its install command after the bump)
- an ORM or API client and its generated code (rerun the generator)
- a linter or formatter and its shared configs and plugins
- a library and the files copied from it into the project

Check the peer ranges of everything in the group against the target version before starting. The lock report script prints the current ones; `npm view plugin@latest peerDependencies` gives the newest.

## Runtime upgrade: Node

Choose the target from the official release schedule, read at the time of the upgrade: production wants a version in long-term support, and the dates are not something to recall. Read the changelog for each major crossed, especially removed APIs and changed defaults.

The version is recorded in more places than one, and they have to agree afterwards:

- `.nvmrc`, `.node-version` or `.tool-versions`; a `volta` field in `package.json`
- `engines.node` in `package.json` (enforced on install only when `engine-strict=true` is set in `.npmrc`)
- the major of `@types/node`, which describes the runtime's API. Types newer than the runtime let code call functions that do not exist when it runs
- CI: the version or matrix in the setup step
- Dockerfiles (`FROM node:22-slim`) and the runtime setting of the hosting platform or function service
- `target` and `lib` in `tsconfig`, and the bundler's build target, when they are meant to follow the runtime
- the README and the agent context file

```bash
git grep -n -E "node-version|FROM node|\"node\": *\"|nodejs[0-9]+|setup-node" -- . ':!*lock*'
```

A project with none of these records has an undeclared dependency on whatever Node the author runs. If its scripts use a feature tied to a version (running TypeScript files directly, the built-in test runner, a built-in module added recently, `--env-file`), look up in the Node documentation's history table for that API when it arrived and when it stopped being experimental, and write that floor into `engines`. Adding the record is a valid outcome of a runtime pass even when the version does not change.

Procedure:

1. Install the new Node beside the old with the version manager in use, and switch to it.
2. Delete `node_modules` and run `npm ci`. The lockfile should not change. Native addons are rebuilt or downloaded for the new version here; one with no build for it blocks the upgrade until it is updated or replaced.
3. Run the baseline. Run the tests once more with `node --throw-deprecation` (or `--trace-deprecation` to see where warnings come from) and list what is reported.
4. Fix, then update every record from the list above in one commit, with `@types/node` moved to the matching major.
5. For a library, keep the old version in the CI matrix as long as `engines` allows it. For an application, switch CI and the deployment image in the same change, so no environment runs a version the tests did not.

Node bundles npm, so a Node major often brings an npm major. If the lockfile is rewritten in a new format on the first install, commit that alone, before any version moves.

## Runtime upgrade: Python

Records to update together: `.python-version`; `requires-python` in `pyproject.toml` (or `python_requires` in `setup.cfg` or `setup.py`) and the trove classifiers; the environments in `tox.ini` or `noxfile.py`; the CI matrix; Dockerfiles (`FROM python:3.13-slim`) and the hosting platform's runtime setting; and the target version given to the linter, formatter and type checker.

1. Read the "What's New" page for each version crossed, and its "Removed" and "Deprecated" sections in particular. Standard library modules are removed on a published schedule, and a removal shows up as an `ImportError` in your code or in a dependency.
2. On the current version first, run the tests with `python -W error::DeprecationWarning` (or `-X dev` for a broader set of warnings) and fix what is reported. Those are the next version's failures, found while everything else still works.
3. Check that every compiled dependency publishes wheels for the new version, on the package index's file list or by a trial install in a fresh environment. Without a wheel, the installer tries to build from source and usually fails on a missing compiler or header; that package has to be upgraded first or it blocks the move.
4. Create a new virtual environment with the new interpreter. Do not reuse the old one, since its compiled packages target the old version.
5. Resolve the lockfile again under the new version. A universal lockfile (uv, poetry) may only need a check. A compiled `requirements.txt` is specific to the Python it was compiled under, so regenerate it under the new one.
6. Run the baseline, fix, then update the records in one commit. Add the new version to the CI matrix beside the old one first, and drop the old one in a later change, once nothing deploys on it.

## Compiler, bundler and test runner

These tools judge everything else, so each is upgraded alone and compared by its output, not only by its exit code.

- Compiler or type checker: the error count before and after, with the config unchanged. New errors are either real findings or a new default; the release notes say which.
- Bundler: the list of output files with sizes, the presence of source maps, the browser or runtime target, how environment variables and static assets are handled, and the development server's settings. Build before and after and diff the listings. Open the built application, since a bundler can emit a valid bundle that fails to load a worker or a WebAssembly file.
- Test runner: the number of tests discovered and run, before and after. A runner upgrade that changes its file patterns can run fewer tests and report success. Snapshot format changes are regenerated in their own commit, after confirming the diff is format only.
- Formatter or linter: the reformat lands alone, in a commit that contains nothing else, and can be listed in `.git-blame-ignore-revs`.

## Replacing an abandoned package

First establish that it is abandoned, from the registry and the repository and not from reputation: the date of the last release (`npm view name time.modified`), a `deprecated` message (`npm view name deprecated`), an archived repository, a maintainer's statement, or an open advisory with no fixed version. Age alone is not the test. A small, finished package with no advisories and no incompatibility with the current runtime can stay.

Options, cheapest first:

1. Drop it, because the platform or standard library now does the job at the runtime version the project supports.
2. Move to the successor the maintainers name. The deprecation message usually says which.
3. Move to a maintained fork or a different library.
4. For a very small package, copy its source into the repository under its licence, with a note of origin and version.

Judge a candidate against what the project uses (the usage map from section 2), not against the old package's whole API: licence, recent releases and answered issues, supported runtimes, types, size, and how many dependencies of its own it brings (`npm view candidate dependencies`).

Procedure for a utility-sized package:

1. List the functions the project calls from the old package. It is usually a handful.
2. Pin their present behaviour with characterisation tests, including the awkward inputs: empty values, time zones, non-ASCII text, rounding, very large numbers (`test-first` covers how).
3. Create one wrapper module that exports those functions under the project's own names, implemented with the old package, and point every caller at it. This commit is mechanical and changes no behaviour; the procedure for moving callers is in `tidy-code`.
4. Change the wrapper's implementation to the new package. The tests now show each difference. For each one, either adapt inside the wrapper to keep the old behaviour, or accept the new behaviour with the user's agreement and record it.
5. Remove the old package with the manager (`npm uninstall name`), together with its types package and any config entry, install cleanly, run the checks, and search for leftover imports.
6. Keep the wrapper if it is the one place a future swap would happen. Inline it if it only passes calls through and the team prefers direct imports.

A framework, an ORM or a UI kit cannot be hidden behind a thin wrapper. Replacing one is a migration project: plan it with `plan-and-build`, move one route, screen or model at a time, and keep both running until the last one moves.

## When to stop and revert

Stop the group when a checklist item has no known fix, when a package that has to move with it has no compatible release, when a failure is still unexplained after a time box agreed with the user, or when the changed area turns out to have no safety net.

Then revert the whole group to the last green commit and record:

- the version tried and the exact error or failing check
- what would unblock it: an upstream issue or release, a plugin update, a missing test
- which prerequisites were completed and stay valid on the old version, such as cleared deprecation warnings, unified import paths, new characterisation tests or version records. Those can be merged without the upgrade and make the next attempt shorter.
