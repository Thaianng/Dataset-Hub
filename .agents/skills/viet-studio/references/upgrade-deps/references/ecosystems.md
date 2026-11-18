# Package manager commands by ecosystem

Read this at step 2 of the workflow for any manager other than npm, before resolving a lockfile conflict, and whenever a command in guide.md has no equivalent you are sure of.

## Contents

- How to use this file
- Which manager the project uses
- npm
- pnpm
- yarn (classic and berry)
- Python with pip and pip-tools
- Python with uv
- Python with poetry
- Rust with cargo
- Go modules
- Lockfile conflicts in any ecosystem
- What holds everywhere

## How to use this file

Each section answers the same seven questions: what the lockfile is, how to install exactly what it says, how to see what is behind, how to move a version, why a package is installed, how to find and merge duplicates, and how to audit and override.

The npm and uv commands here were run against npm 11 and uv 0.13. The others come from each tool's documentation. Package managers change their own flags between majors, so when a flag is rejected, read the tool's help for that command (`npm help update`, `pnpm update --help`, `cargo help update`) and use what the installed version offers. Do not guess a flag: a wrong one that is silently ignored can turn a locked install into a floating one.

A dry run is a hint, not evidence. With npm 11, `npm update --package-lock-only --dry-run` printed "up to date" for a lockfile that the same command without `--dry-run` changed in more than thirty places. To preview a change, make it on a branch or in a copy of the manifest and lockfile, and read the lockfile diff.

## Which manager the project uses

Look at the lockfile in the repository, then at what CI runs. Do not introduce a second manager: two lockfiles drift apart and nobody knows which one production used.

| File present | Manager |
|---|---|
| `package-lock.json` or `npm-shrinkwrap.json` | npm |
| `pnpm-lock.yaml` | pnpm |
| `yarn.lock` | yarn; `yarn --version` says 1.x (classic) or 2 and later (berry), and berry also has `.yarnrc.yml` |
| `bun.lock` or `bun.lockb` | bun (not covered here; use `bun --help`) |
| `requirements.in` next to `requirements.txt` | pip-tools, or uv in its pip-compatible mode |
| `uv.lock` | uv |
| `poetry.lock` | poetry |
| `Cargo.lock` | cargo |
| `go.mod` and `go.sum` | go modules |

For JavaScript, the `packageManager` field in `package.json` pins the manager and its version (`"packageManager": "pnpm@10.4.1"`), and corepack reads it. Record the manager's version before starting. Upgrading the manager is its own toolchain bump, because a new major can rewrite the lockfile format.

## npm

The lockfile is `package-lock.json`. It records the exact version, source URL and integrity hash of every package in the tree. npm 7 and 8 write `lockfileVersion` 2, npm 9 and later write 3.

| Need | Command | Notes |
|---|---|---|
| Install exactly the lockfile | `npm ci` | Deletes `node_modules` first, and fails if lockfile and manifest disagree, which is the check you want |
| What is behind | `npm outdated` | Columns are current, wanted (newest inside the declared range) and latest. Needs an installed tree: without `node_modules` it showed every package as missing and left out the dev dependencies |
| What exists | `npm view name versions --json`, `npm view name dist-tags` | `npm view name@version peerDependencies engines deprecated` for one version's constraints; `npm view name time --json` for release dates; `npm view name repository.url` to find the changelog |
| The tree | `npm ls`, `npm ls --all`, `npm ls name` | Add `--package-lock-only` to read the lockfile instead of `node_modules` |
| Why is it installed | `npm explain name` (alias `npm why`) | Needs `node_modules`. From a lockfile alone use `npm ls name --package-lock-only` |
| Move inside the range | `npm update name` | Lockfile changes, manifest does not. It also works for a transitive package by name, and then moves only that entry. For a direct dependency it moves the package and its own dependencies |
| Move to a chosen version | `npm install name@1.4.2` | Rewrites the declared range to `^1.4.2`. Add `--save-exact` for a pin |
| Change the lockfile only | add `--package-lock-only` | Resolves and writes the lockfile without touching `node_modules`; follow with `npm ci` |
| Compare two published versions | `npm diff --diff=name@1.4.1 --diff=name@1.4.2` | `--diff-name-only` first for the file list, then file paths as arguments for the parts that matter |
| Duplicates | `npm ls name`, `npm find-dupes`, `npm dedupe` | `find-dupes` reports what `dedupe` would do |
| Audit | `npm audit`, `npm audit --omit=dev`, `npm audit --audit-level=high` | `--omit=dev` shows what reaches production. `npm audit signatures` checks registry signatures |
| Apply fixes | `npm audit fix` | Stays inside declared ranges. Read the lockfile diff afterwards. `--force` may install breaking majors: do not use it as a first move |
| Manifest fields | `npm pkg get overrides engines`, `npm pkg set engines.node=">=22"` | Edits `package.json` without hand-typing JSON |

Override a transitive version with the `overrides` field in `package.json`, then run `npm install` so the lockfile follows:

```json
{
  "overrides": {
    "vulnerable-lib": "2.4.1",
    "some-parent": { "nested-lib": "^3.1.0" }
  }
}
```

The first form applies everywhere in the tree, the second only under `some-parent`. An override is not checked against the parent's own range, so it can force a version the parent was never tested with. Keep the reason next to it in the commit message and in the hand-over report, since JSON has no comments.

Peer conflicts appear as an `ERESOLVE` error naming the package, the range it wants and what the tree has. Read it as a real constraint: either the plugin has a newer release that accepts the new version, or the upgrade waits. `--legacy-peer-deps` and `--force` make the error go away by ignoring the constraint, and the mismatch then shows up at run time.

Packages with install scripts run code on install. `--ignore-scripts` skips them (and `npm rebuild name` runs them later for the ones you need). Recent npm versions also accept `--before <date>` and a minimum release age setting, which refuse versions published too recently to have been looked at; check `npm install --help` for what the installed version supports.

When an install is broken and the lockfile is intact: delete `node_modules`, run `npm ci`, and only then suspect the cache (`npm cache verify`) or the environment (`npm doctor`).

## pnpm

The lockfile is `pnpm-lock.yaml`. Packages live in a content-addressed store and `node_modules` holds links, so a package can only import what it declares. An upgrade or a move from npm can therefore surface "phantom" imports of packages that were never declared; the fix is to declare them.

- Install exactly the lockfile: `pnpm install --frozen-lockfile` (the default when pnpm detects CI).
- What is behind: `pnpm outdated`; add `-r` in a workspace.
- Move inside the range: `pnpm update name`. Move past it: `pnpm update name --latest`, or `pnpm add name@version` for a chosen version. `pnpm update --interactive` lets a person pick.
- Lockfile only: `pnpm install --lockfile-only`.
- Why is it installed: `pnpm why name`.
- Duplicates: `pnpm dedupe`, and `pnpm dedupe --check` to report only.
- Audit: `pnpm audit`, with `--prod` to leave out dev dependencies. `pnpm audit --fix` works by writing overrides into the manifest, so treat its output as temporary overrides that need a removal note.
- Overrides: the `pnpm.overrides` object in the root `package.json` (newer versions also read `overrides` from `pnpm-workspace.yaml`); a key such as `"parent>child"` limits the override to one parent.
- Install scripts: recent majors do not run dependency build scripts unless the package is on an allow list in the project config. After an upgrade, a native module that silently did not build is a likely cause of "module not found" at run time; check the install output for skipped builds.
- Peer rules live under `pnpm.peerDependencyRules`. As with npm, loosening them hides the constraint and does not satisfy it.

## yarn (classic and berry)

The lockfile is `yarn.lock` in both, in different formats. Find out which yarn it is before typing anything, since the commands differ.

| Need | Classic (1.x) | Berry (2 and later) |
|---|---|---|
| Install exactly the lockfile | `yarn install --frozen-lockfile` | `yarn install --immutable` |
| What is behind | `yarn outdated` | `yarn upgrade-interactive` shows it; an `outdated` command needs a plugin |
| Move inside the range | `yarn upgrade name` | `yarn up name` moves to the newest and rewrites the range, so give a range: `yarn up name@^1.4.0` |
| Move to a chosen version | `yarn upgrade name@1.4.2`, or `yarn upgrade name --latest` | `yarn up name@1.4.2` |
| Why is it installed | `yarn why name` | `yarn why name` |
| Duplicates | no built-in command; the separate `yarn-deduplicate` tool | `yarn dedupe`, and `yarn dedupe --check` |
| Audit | `yarn audit` | `yarn npm audit`, with `--all --recursive` for the whole tree |
| Override | `resolutions` in `package.json` | `resolutions` in `package.json` |

`resolutions` takes a package name or a path pattern (`"parent/child": "1.2.3"`). Like npm overrides, it is not checked against the parent's range.

## Python with pip and pip-tools

Plain `pip install -r requirements.txt` with loose versions has no lockfile: each install resolves again. pip-tools adds one. Top-level requirements go in `requirements.in`, and `pip-compile` writes a fully pinned `requirements.txt`, which is the lockfile and is committed.

- Regenerate without moving anything unnecessary: `pip-compile` (it keeps existing pins that still satisfy the input). With hashes: `pip-compile --generate-hashes`.
- Install exactly the lockfile: `pip-sync requirements.txt` in a virtual environment (it also removes what is not listed), or `pip install --require-hashes -r requirements.txt` when hashes are present.
- What is behind: `pip list --outdated` in the environment. What exists: `pip index versions name`.
- Move one package: `pip-compile --upgrade-package name` or `--upgrade-package 'name==2.3.1'`. Move everything: `pip-compile --upgrade`, which is a routine batch of the whole tree in one step, so prefer one package or one group at a time.
- Why is it installed: the "via" comments `pip-compile` writes under each pin, `pip show name` (its "Required-by" line), or the separate `pipdeptree --reverse --packages name`.
- Conflicts in the environment: `pip check`.
- Audit: the separate `pip-audit` tool, for example `pip-audit -r requirements.txt`.
- Override: a constraints file passed with `-c constraints.txt` narrows the version of a transitive package. It cannot force a version that a parent's requirement excludes; then the parent has to move.
- pip has no dedupe, because an environment holds one version of each package. Two packages that need incompatible versions of a third is a resolution error, not a duplicate.

Do not edit pins in a compiled `requirements.txt` by hand: the next `pip-compile` overwrites the edit, and the hashes no longer match.

## Python with uv

The lockfile is `uv.lock`, written from `pyproject.toml`. It is universal: one file covers every platform and Python version the project supports.

- Install exactly the lockfile: `uv sync --locked` fails if the lockfile is out of date with `pyproject.toml`; `uv sync --frozen` uses the lockfile without checking. `uv lock --check` only checks.
- What is behind: `uv tree --outdated`. The tree: `uv tree`.
- Move one package: `uv lock --upgrade-package name`, or `--upgrade-package 'name==2.3.1'` for a chosen version. Move everything: `uv lock --upgrade`. To change the declared constraint, `uv add 'name>=2.3'`.
- Why is it installed: `uv tree --invert --package name`.
- Audit: recent versions have `uv audit`; if the installed one does not, export the lockfile and use `pip-audit`.
- Override: in `pyproject.toml` under `[tool.uv]`, `constraint-dependencies` narrows a version and `override-dependencies` replaces a parent's requirement outright. Prefer the constraint; the override can produce a combination the parent rejects.
- Python version: `uv python pin 3.13` writes `.python-version`, and `requires-python` in `pyproject.toml` states the supported range. Both move in a runtime upgrade.
- pip-tools workflow without pip-tools: `uv pip compile requirements.in -o requirements.txt`, with the same `--upgrade-package` and `--generate-hashes` flags, and `uv pip sync requirements.txt`.

## Python with poetry

The lockfile is `poetry.lock`, written from `pyproject.toml`.

- Install exactly the lockfile: `poetry install`. Removing packages that are no longer listed is `poetry install --sync` in 1.x and `poetry sync` in 2.x.
- Check that lockfile and manifest agree: `poetry check --lock`.
- What is behind: `poetry show --outdated`. The tree: `poetry show --tree`. Why is it installed: `poetry show --why name` (check `poetry show --help` on older versions).
- Move inside the constraint: `poetry update name`. Move past it: `poetry add 'name@^2.0'`, which rewrites the constraint.
- Regenerate the lockfile without upgrading: in 2.x plain `poetry lock` keeps existing versions; in 1.x that needs `poetry lock --no-update`, and plain `poetry lock` upgrades everything. Check the version first, because the same command means opposite things.
- Audit: nothing built in. Export the requirements and run `pip-audit`, or use an audit plugin.
- Override: there is no override mechanism. Declare the transitive package as a direct dependency with the needed constraint, and note that it is there only for that reason.

## Rust with cargo

The lockfile is `Cargo.lock`, committed for applications. `Cargo.toml` version requirements are caret ranges by default: `serde = "1.0.200"` means `^1.0.200`, and `0.4.2` allows patches only.

- Build exactly the lockfile: add `--locked` to `cargo build` or `cargo test`; it fails if the lockfile would have to change.
- What is behind: `cargo update --dry-run` shows what would move inside the ranges. For newer majors, the separate `cargo outdated` tool, or `cargo search name` for the latest version.
- Move inside the range: `cargo update -p name`, or `cargo update -p name --precise 1.4.2` for a chosen version. Plain `cargo update` moves the whole tree.
- Move past the range: edit the requirement in `Cargo.toml` (or `cargo add name@2`), then build so the lockfile follows.
- Why is it installed: `cargo tree -i name` (inverted tree).
- Duplicates: `cargo tree -d`. Two semver-incompatible versions of one crate can coexist and often do. It becomes a compile error when a type from one version is passed to code expecting the other, which reads as "expected `Foo`, found `Foo`".
- Audit: the separate `cargo audit` tool (or `cargo deny`).
- Override: a `[patch.crates-io]` section in `Cargo.toml` pointing at a git revision or path. Note the upstream fix it waits for.
- Toolchain: `rust-toolchain.toml` pins the compiler, and `rust-version` in `Cargo.toml` states the minimum. A dependency upgrade can raise the minimum compiler it needs, so check both.

## Go modules

`go.mod` lists the minimum version of each module and the Go version; the build uses the highest minimum anyone asks for (minimal version selection), so the result is reproducible from `go.mod` alone. `go.sum` holds checksums. It is not a lockfile, and nothing reads versions from it.

- What is behind: `go list -m -u all`. Versions of one module: `go list -m -versions example.com/mod`.
- Move one module: `go get example.com/mod@v1.4.2`. Patches of everything: `go get -u=patch ./...`. Minors and patches of everything: `go get -u ./...`, which is a whole-tree batch.
- After any change: `go mod tidy`, then build and test. With a `vendor` directory, also `go mod vendor`.
- Why is it installed: `go mod why -m example.com/mod`, and `go mod graph` for the edges.
- A major from version 2 on is a different import path (`example.com/mod/v2`). A major upgrade means changing imports in the code, and both majors can be imported side by side during the migration.
- Audit: the separate `govulncheck ./...`, which reports only vulnerabilities whose affected functions the code actually calls. That is the reachability question from the advisories step, answered by a tool.
- Override: `replace` and `exclude` directives in `go.mod`. A `replace` applies only in the main module, so it does not help consumers of a library.
- Toolchain: the `go` line in `go.mod` is the minimum language version and the optional `toolchain` line selects the compiler. `go get go@1.24` moves it. A dependency that needs a newer Go raises the `go` line for the whole module.
- Integrity: `go mod verify`. A conflict in `go.sum` is resolved by keeping both sides' lines and running `go mod tidy`.

## Lockfile conflicts in any ecosystem

The procedure is the same everywhere, because a lockfile is computed output:

1. Resolve the manifest (`package.json`, `pyproject.toml`, `Cargo.toml`, `go.mod`, `requirements.in`) by hand first. It is the source of truth and it is small enough to read.
2. Take one side's lockfile whole. Prefer the base branch's, so that only your branch's changes get resolved again. Name the branch instead of using `--ours` or `--theirs`, whose meaning swaps between a merge and a rebase: `git checkout origin/main -- <lockfile>`.
3. Run the manager's lock-only command for the merged manifest: `npm install --package-lock-only`, `pnpm install --lockfile-only`, `yarn install`, `uv lock`, `poetry lock` (2.x) or `poetry lock --no-update` (1.x), `pip-compile`, `cargo build` or `cargo update -p name` for the packages involved, `go mod tidy`.
4. Compare with the base branch's lockfile. Only the packages your branch meant to change should differ. If dozens moved, the lockfile was resolved from nothing; go back to step 2.
5. Install from the result cleanly and run the checks.

Two shortcuts to avoid:

- Deleting the lockfile and installing. Every range resolves to its newest match, which upgrades the whole tree with no review.
- Running the install on a lockfile that still contains conflict markers. Some managers accept this and merge for you, but with npm 11 the result matched a full regeneration: in a test where the conflict concerned one package, sixty-one version entries moved. Taking the base branch's lockfile first and then running the same command moved only the two packages the branch had changed.

## What holds everywhere

- The manifest states intent and the lockfile states fact. Change the manifest with a command, let the manager compute the lockfile, and commit both together.
- CI and production install with the locked or frozen mode. If they install with the plain command, the lockfile is advice and every deploy is an unreviewed upgrade; report that as a follow-up for `ship-safely`.
- An in-range update is still a code change. Semver is a promise by the author, and a patch can break; the checks decide.
- Overrides and patches are debts with a due date. Each one names the upstream release that makes it unnecessary.
- One manager, one lockfile, one version of the manager, written down where the next person will find it.
