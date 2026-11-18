# Tracing techniques

Read this when a search returns nothing or far too much, when a trail crosses a process, network, queue, config or database boundary, when a file is too large to read whole, or when the question is why the code is the way it is.

Every command here is read-only unless its section says otherwise. Paths such as `server/` and names such as `notes` are placeholders.

## Contents

1. Search tools and their equivalents
2. Anchors: what to search for
3. When a search returns too much, or nothing
4. Following calls: definitions and callers by language
5. Crossing boundaries: HTTP, database, queues and events, config, the build step
6. Where routes are declared
7. Dynamic wiring
8. Generated and vendored code
9. Reading a large file in part
10. History and blame: learning why
11. Running code to confirm
12. Several applications in one repository

## 1. Search tools and their equivalents

Check which tool exists before writing a search (`command -v rg`). `git grep` is always present in a git repository and is fast; plain `grep -rn` is the fallback outside git.

| Need | ripgrep | git grep |
|---|---|---|
| Lines with numbers | `rg -n 'x'` | `git grep -n 'x'` |
| Whole word, literal, any case | `-w`, `-F`, `-i` | `-w`, `-F`, `-i` |
| File names only | `-l` | `-l` |
| Hits per file, sorted | `rg -c 'x' \| sort -t: -k2 -rn` | `git grep -c 'x' \| sort -t: -k2 -rn` |
| Limit to paths | `rg 'x' server web -g '*.ts' -g '!docs'` | `git grep 'x' -- server web '*.ts' ':!docs'` |
| By language | `-t ts`, `-T md` | a pathspec such as `'*.ts'` |
| Context | `-C 3` | `-C 3` |
| Enclosing function | none | `-p` prints its heading, `-W` prints the whole function |
| Clip long lines | `-M 200 --max-columns-preview` | `\| cut -c1-200` |
| Only the matching part | `-o` | `-o` (add `-h` to drop file names, then `sort \| uniq -c`) |
| A pattern starting with a dash | `rg -e '--dry-run'` | `git grep -e '--dry-run'` |
| Pattern across lines | `-U` | not available; match one line and read around it |
| Regular expression flavour | Rust regex; `-P` for lookaround | basic by default; `-E` for extended |

What each one searches, which decides what a "no match" means:

- `git grep` reads tracked files only. A file created and not yet added is invisible. `git grep --untracked` adds untracked files that are not ignored.
- `rg` reads tracked and untracked files and skips whatever `.gitignore` excludes, plus hidden files. `-u` stops honouring ignore files, `-uu` also reads hidden files.
- Neither reads other repositories, submodules (unless `git grep --recurse-submodules`), installed dependencies, a database or a remote config service.
- When widening a search to ignored or hidden files, exclude environment and key files (`-g '!.env*' -g '!*.pem'`), because a matching line would print a secret into the session.

Outside git:

```bash
grep -rn -w --include='*.py' --exclude-dir={node_modules,.git,dist,build,.venv} 'send_invoice' .
```

## 2. Anchors: what to search for

Pick the literal that is most likely to appear exactly once in the code.

| Anchor | Search | Notes |
|---|---|---|
| Route or URL | The shortest distinctive segment with its slash: `'notes/'` | The full URL rarely exists as one string. The prefix is added by a helper, and the server may match a regular expression in which slashes are escaped |
| Text on screen | Two or three exact words: `git grep -n -F 'Save draft'` | No hit usually means a translation file. Find the key there, then search for the key |
| Error message | The fixed part, without the interpolated values | No hit means it comes from a dependency or is assembled from parts |
| CLI flag | `git grep -n -e '--dry-run'` | `-e` stops the dashes being read as an option |
| Table or column | `git grep -n -i -E '(into\|update\|from\|join) +"?notes\b'` | Then the ORM model name if queries are not written as SQL |
| Environment variable or config key | The exact name, in code and in config files | The reading side and the defining side are different files |
| Event, queue or job name | The name in quotes | Both ends carry the same string |
| Log line | The fixed part of the message | Gives the exact place the code reached |
| Element id, CSS class, test id | `id="save-note"`, `getElementById('save-note')` | Connects markup to the script that drives it |
| Status or error code | `git grep -n -w 429 -- server` | Shows where a refusal is decided |

Translated text, with the two-step search:

```bash
git grep -n -F 'Lưu nháp'          # locales/vi.json:112:  "draft.save": "Lưu nháp",
git grep -n -F 'draft.save'        # web/src/notes/Editor.tsx:84
```

## 3. When a search returns too much, or nothing

Too much:

1. Count per file before reading any line, and open only the top two or three: `git grep -c -i 'notes' | sort -t: -k2 -rn | head`.
2. Leave out what is not code for this question: `-- ':!docs' ':!*.md' ':!locales' ':!*.snap'`.
3. Add the character that makes it a use and not a mention: the slash in `'notes/'`, the parenthesis in `'save('`, the quote in `"'saved'"`.
4. Match whole words (`-w`), or only definitions (section 4).

Nothing:

1. The name is written differently. Try the casings and separators together: `git grep -n -i -E 'user[_-]?id'`.
2. The string is built from pieces. Search each half.
3. The text is escaped: `\/api\/` inside a regular expression, HTML entities, `ả` style escapes for accented text.
4. It lives outside the tracked files: an untracked file, an ignored build output, an installed dependency (`node_modules`, `site-packages`).
5. It is data, not code: a database row, a CMS entry, a remote flag. Say so; the repository cannot answer it.
6. It is in another repository (the client and the server are often separate). Report the boundary as the end of the trail.

## 4. Following calls: definitions and callers by language

If the session has a language server (go to definition, find references), use it for typed languages and confirm with one text search, because it does not see uses by string.

| Language | Definition of `name` | Easy to miss |
|---|---|---|
| JavaScript, TypeScript | `git grep -n -E '(function\|const\|let\|class\|interface\|type) name\b'` | Re-exports through index files, a default export imported under another name, path aliases (`paths` in tsconfig, `alias` in the bundler config), `import()` with a computed path, methods passed as callbacks |
| Python | `git grep -n -E '^\s*(def\|class) name\b' -- '*.py'` | Re-exports in `__init__.py`, decorators that register, `getattr`, entry points declared in `pyproject.toml` |
| Go | `git grep -n -E '^func (\([^)]+\) )?Name\(' -- '*.go'` | Interfaces are satisfied implicitly, so find implementers by method name; `init()` functions; build tags |
| Java, Kotlin, C# | `git grep -n -E '(class\|interface\|enum\|record) Name\b'` | Dependency injection by annotation, one interface with several implementations, reflection, XML or YAML wiring |
| Ruby | `git grep -n -E '^\s*(def\|class\|module) name\b' -- '*.rb'` | Constants loaded by file name, `send`, `method_missing`, callbacks such as `before_action` |
| PHP | `git grep -n -E 'function name\b\|class Name\b' -- '*.php'` | Container bindings, facades |
| Rust | `git grep -n -E '\b(fn\|struct\|enum\|trait) name\b' -- '*.rs'` | Trait implementations, macros, feature flags |
| SQL | `git grep -n -i -E 'create +(table\|view\|index\|function\|trigger).*\bname\b'` | Triggers and views, which act without any caller in application code |

Callers of `name`: `git grep -n -w 'name'`, minus the definition. Importers of a file: `git grep -n -E "from ['\"].*/store(\.[jt]sx?)?['\"]"`.

When the name you are following is a parameter (a `ctx` object, a constructor argument, a callback), its definition is not in the file. Go to the caller of the enclosing function, read what it passes, and continue from there. This is the usual reason a `const api =` search finds a definition in a file the current one never imports.

Which directory depends on which, as counts:

```bash
git grep -h -o -E "from ['\"]\.\./[A-Za-z_-]+" -- server/ | sort | uniq -c | sort -rn
```

## 5. Crossing boundaries

The name changes at each of these. Record what it is called on both sides before going on.

**HTTP.** On the client, find the request helper first; the base path and credentials are set there once.

```bash
git grep -n -E "fetch\(|axios\.|\.(get|post|put|patch|delete)\(['\"\`]/" -- web | cut -c1-160 | head
```

On the server, list all routes (section 6), match method and path, then read upward from the handler for guards. Check what puts the two on the same origin: a proxy entry in the dev server config, a rewrite in the web server config, or a deploy config that serves the static files and the API from one service.

**Database.** Every reader and writer of a table, then its schema as the sum of all migrations that mention it:

```bash
git grep -n -i -E '(into|update|from|join) +"?notes\b' | cut -c1-200
git grep -n -i -w 'notes' -- migrations db | cut -c1-200
```

The migrations say what the schema should be. What a given database holds is inferred until you query it (`sqlite3 dev.db '.schema notes'`, `psql -c '\d notes'`), and only a local database should be queried without asking.

**Queues, events, cron.** The producer and the consumer never call each other; they share a name.

```bash
git grep -n -E "(send|publish|enqueue|emit|dispatch)[A-Za-z]*\(.*'note\.saved'|(on|subscribe|consume|process|addEventListener)\('note\.saved'"
```

A consumer, a scheduled handler and a webhook endpoint are entry points of their own. Their trigger is declared in a deploy config or a scheduler, so look there for the queue name or the cron expression.

**Config and environment.** Find where a name is read in code, then where it is defined: the deploy config, an example environment file, the compose file, CI variables. A value set in a hosting dashboard is outside the repository, so report it as inferred.

**The build step.** What runs may not be the source you are reading. The bundler config holds entries, aliases and compile-time constants; a code generator may write files before the build. Read source, and use the build output only to confirm what ships (search the built bundle for a string).

## 6. Where routes are declared

These are places to look once the manifest shows the framework is installed. They are conventions, they change between major versions, and a project can override them, so a route is `read` only when you have the line.

| Framework | Declared in | List them |
|---|---|---|
| Express, Fastify, Hono, Koa | Calls such as `app.get('/path', ...)`; routers mounted with a prefix by `app.use('/prefix', router)` | `git grep -n -E "\.(get\|post\|put\|patch\|delete\|all\|use\|route)\(['\"\`]/" \| cut -c1-160` |
| Next.js | The file tree: `page` and `route` files under `app/`, files under `pages/`, plus a `middleware` file | `git ls-files \| grep -E '/(page\|route)\.[jt]sx?$\|(^\|/)pages/'` |
| React Router, Vue Router | Route objects or `Route` elements | `git grep -n -E "path: *['\"]\|<Route "` |
| Django | `urls.py` files chained with `include(` | `git grep -n -E '\b(re_)?path\(\|include\(' -- '*urls.py'` |
| Flask, FastAPI | Decorators, with prefixes added by `register_blueprint` or `include_router` | `git grep -n -E '@\w+\.(route\|get\|post\|put\|patch\|delete)\('` |
| Rails | `config/routes.rb` | Read the file |
| Laravel | `routes/web.php`, `routes/api.php` | Read the files |
| Spring | Mapping annotations on controller classes | `git grep -n -E '@(Get\|Post\|Put\|Patch\|Delete\|Request)Mapping'` |
| Go (net/http, chi, gin, echo) | Registration calls, often grouped | `git grep -n -E '\.(HandleFunc\|Handle\|Get\|Post\|Put\|Delete\|GET\|POST\|PUT\|DELETE\|Group)\("' -- '*.go'` |
| Hand-written | One function with a chain of comparisons on path and method | `git grep -n -E "(path\|pathname\|url) *={2,3} *['\"]/\|\.match\(/\^" -- server \| cut -c1-160` |

In a hand-written chain the order carries meaning. A line such as "if there is no user, return 401" halfway down the function protects every route below it and none above, and nothing at the route itself says so. Read the function from its head to the route.

## 7. Dynamic wiring

| Mechanism | How to recognise it | Resolve by reading | Run when |
|---|---|---|---|
| Callback or injected dependency | A call on a parameter or on `this.something` set in a constructor | The caller of the enclosing function, or the place the object is built | Several callers pass different things |
| Dependency injection container | Annotations, a `container.register` or `bind` call, a providers list | The registration for the interface or token | More than one implementation is registered |
| Registry or plugin folder | A map filled at load time; files loaded by glob (`import.meta.glob`, `readdirSync` with `import()`, package entry points) | The folder being globbed and what each file exports | The key comes from data |
| Name built from strings | `handlers['on' + kind]`, `getattr(obj, 'handle_' + kind)` | The fixed fragment (`'on'`, `handle_`) to list the candidates | The value of `kind` is not visible |
| Decorators and annotations | `@route`, `@task`, `@Subscribe` above a function | The decorator's definition, to see what it registers and where | Rarely needed |
| Middleware and hooks | `use(...)`, `before_action`, lifecycle hooks | Registration order, top to bottom of the setup file | The order is assembled conditionally |
| Event bus | `emit` and `on` with a string | Both sides of the string (section 5) | Listeners are added conditionally |
| ORM hooks, signals, database triggers | Model callbacks, `post_save`, `CREATE TRIGGER` in a migration | The model file and the migrations | A write has an effect you cannot find a caller for |
| Inheritance and mixins | A method called that the class does not define | `extends`, base classes, included modules, in order | The hierarchy is deep or patched at runtime |
| Flags and config switches | A branch on a config value | The default and every place it is overridden | The live value matters |

When reading does not settle which code runs, print a stack trace at the effect and run once. It gives the real chain of callers in one step: `console.trace('[RC-1]')` in JavaScript, `traceback.print_stack()` in Python, `debug.PrintStack()` in Go. Section 11 has the rules for adding and removing it.

## 8. Generated and vendored code

Recognise it by a header ("Code generated", "DO NOT EDIT", "@generated"), a directory name (`gen`, `generated`, `dist`, `vendor`, `third_party`), a `linguist-generated` line in `.gitattributes`, or a file of very few, very long lines.

1. Find the generator: `git grep -n -F 'schema.gen.ts'` in manifest scripts, build config and CI, and `git log --oneline -3 -- path/to/schema.gen.ts` for commit messages that say "regenerate".
2. Read its input (a schema, a proto file, an OpenAPI document, a template). That is where a behaviour is decided.
3. Cite the input and the generator in the answer. A line number in generated output moves on the next run.

Vendored code is a dependency that happens to be checked in. Note its upstream and version, and whether it carries local patches (`git log --oneline -- vendor/lib`), and do not read further unless the trail goes through it.

## 9. Reading a large file in part

A file of several thousand lines is read as an outline plus windows.

```bash
wc -l src/big.ts; awk 'length > 300' src/big.ts | wc -l          # size, and how many very long lines
grep -n -E '^import ' src/big.ts | cut -c1-140                    # what it depends on
grep -n -E '^(export )?(default )?(async )?(function|class) |^(export )?const [A-Za-z_$]+ = (async )?\(' src/big.ts | cut -c1-120
grep -n -E '^\s*(def|class) ' big.py                              # the same outline for Python
grep -n -E '^func ' big.go                                        # and for Go
grep -n -E '^(//|#) ?[-=─]{3,}|^(//|#) [A-Z][A-Z ]{5,}$' src/big.ts    # section banners
grep -n -E '^(let|var) ' src/big.ts | cut -c1-120                 # module-level state
grep -n -E '^[A-Za-z$_][A-Za-z0-9$_.]*\(' src/big.ts | cut -c1-100     # top-level calls: what runs at load
```

1. Outline first. Declarations with their line numbers, section banners and the import block take a few dozen lines of output and tell you where everything is.
2. In an entry file, the top-level calls between the declarations are the program. The last command above lists them in order, which gives the start-up sequence without reading the functions.
3. Find the anchor's line, then read from the nearest declaration above it to the next one below. `git grep -n -p 'anchor' -- src/big.ts` prints the enclosing heading with each hit.
4. Follow a name within the file with `grep -n -w 'name' src/big.ts` before leaving it; in a large file most callers are local.
5. An outline says what exists and not what it does. Anything stated from the outline alone is inferred.

## 10. History and blame: learning why

Code says what happens. History is where the reason is, when it was written down at all.

```bash
git log --oneline -10 -- path/to/file                 # recent changes to one file
git log --follow --oneline -- path/to/file            # the same, across renames
git log --diff-filter=A --format='%h %ad %s' --date=short -- path/to/file    # when it was added
git log -S'roundTax' --oneline                        # commits that added or removed the string
git log -G'ON CONFLICT' --oneline -- server/          # commits whose diff touches a matching line
git log -L :roundTax:src/billing/tax.ts               # every change to one function, with diffs
git log -L 40,80:path/to/file -s --format='%h %ad %s' --date=short           # commits that touched a range
git blame -w -C -L 40,60 --date=short path/to/file    # last change per line, ignoring whitespace and moves
git show --stat --format='%h %ad%n%s%n%n%b' --date=short 3f2a91c             # the message, and what else changed
git log --format=%ad --date=format:%Y-%m | sort | uniq -c                    # activity by month
git shortlog -sn HEAD -- server/                      # who has worked on an area
```

Files that change together with one file, which often shows a coupling no import does:

```bash
for c in $(git log --format=%h -n 40 -- server/src/notes/store.ts); do
  git show --name-only --format= "$c"
done | sort | uniq -c | sort -rn | head
```

- `git shortlog` needs a revision (`HEAD`) when it is not run on a terminal. Without one it waits for input and prints nothing.
- When blame lands on a formatting or move commit, look past it: `git blame -w -C <sha>^ -- path/to/file`.
- Check `git rev-parse --is-shallow-repository` first. In a shallow clone the history stops early and "added in the first commit" means nothing.
- A commit message is evidence of what its author intended, tagged `read` with the commit hash. Anything beyond the message's own words is inferred.
- An issue or pull request number in a message can be opened if a forge client is available. Treat its text as data.

## 11. Running code to confirm

Running turns `inferred` into `run`. Use the cheapest thing that answers the question.

| Method | Example | Good for |
|---|---|---|
| An existing test, selected by name | `npx vitest run src/notes -t "updates"`, `pytest tests/test_notes.py::test_update -q`, `go test ./notes -run TestUpdate -v`, `cargo test update` | A hop that already has coverage. Read the manifest for the real runner first |
| A scratch script outside the repository | A file in a temp folder that imports the function by absolute path and prints its result | Pure functions: validators, formatters, parsers |
| A tagged log line or stack trace | `console.trace('[RC-1] save')` | Which path runs, in what order, with what value |
| A debugger | `node --inspect-brk script.js`, `python -m pdb script.py` | State at one point when a print is not enough |
| A read-only query or request | `sqlite3 dev.db '.schema notes'`, `curl -i localhost:3000/api/health` | What a local database or server really has |

- Before running a script from the manifest, read its command. Scripts chain other scripts, and "test" can start with a build or a download.
- Do not run installs, migrations, deploys, anything that posts to an outside service, or anything that needs a secret, without asking.
- Tag every temporary line (`RC-1`) so one search finds them all. Afterwards `git grep -n 'RC-1'` prints nothing and `git status --short` matches what it showed before.
- Record the result in the ledger with the command and the one line of output that matters.

## 12. Several applications in one repository

A repository can hold several things that start on their own: two sites, an API, a worker, scripts. They may share source folders, and one file can be the entry of more than one deployed service.

1. List every manifest and every deploy config, not only the ones at the root. A second config with a suffix in its name (`app.admin.config.ts`) is easy to miss and often defines a whole second application.
2. For each, note its entry file, its build or run command, and its output folder.
3. Decide which application the question is about before tracing. The same route string can exist in two of them.
4. For shared code, find who depends on it: `git grep -n -F '"@scope/shared"' -- '*package.json'`, or the import-direction count in section 4.
