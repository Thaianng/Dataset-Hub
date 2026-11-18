#!/usr/bin/env node
// First-pass profile of a repository. Node standard library only. Read-only.
//
//   node repo-profile.mjs <repo-dir> [--top 15] [--since "12 months ago"] [--json]
//
// Prints: file inventory, lines by language, top-level directories, largest text files,
// manifests with their scripts, entry-point candidates, test locations, docs, and (in a
// git repository) age, authors, recent commits and the most-changed files.
// Exit 0: profile printed. Exit 2: bad usage or unreadable directory.
//
// It counts and lists. It does not parse code, follow imports or run anything from the
// repository. Dotfiles (.env and friends) and key or certificate files are counted but
// never opened.

import { readFileSync, readdirSync, statSync, existsSync, openSync, readSync, closeSync } from 'node:fs';
import { join, basename, extname, resolve, dirname, posix } from 'node:path';
import { execFileSync } from 'node:child_process';

const SKIP_DIRS = new Set(['.git', 'node_modules', 'dist', 'build', 'out', 'target', 'vendor', 'coverage', '.next', '.nuxt', '.svelte-kit', '.turbo', '.cache', '.venv', 'venv', '__pycache__', '.tox', '.gradle', '.idea', '.vscode', 'Pods', 'DerivedData', '.wrangler', '.parcel-cache', 'bower_components']);
const OUTPUT_DIR = /(^|\/)(dist|build|out|target|coverage|\.next|vendor|node_modules)(\/|$)/;
const LOCKFILES = new Set(['package-lock.json', 'yarn.lock', 'pnpm-lock.yaml', 'bun.lockb', 'bun.lock', 'Cargo.lock', 'poetry.lock', 'uv.lock', 'Pipfile.lock', 'go.sum', 'composer.lock', 'Gemfile.lock', 'flake.lock']);
const SECRET_NAME = /\.(pem|key|p12|pfx|jks|keystore)$|^id_(rsa|dsa|ecdsa|ed25519)|credentials|secrets?\.(json|ya?ml|toml)$/i;
const MAX_BYTES = 5 * 1024 * 1024;

// extension -> [language, kind]; kind is code, markup, data or docs
const LANG = {};
const add = (kind, lang, ...exts) => { for (const e of exts) LANG[e] = [lang, kind]; };
add('code', 'TypeScript', '.ts', '.tsx', '.mts', '.cts');
add('code', 'JavaScript', '.js', '.jsx', '.mjs', '.cjs');
add('code', 'Python', '.py', '.pyi');
add('code', 'Go', '.go');
add('code', 'Rust', '.rs');
add('code', 'Java', '.java');
add('code', 'Kotlin', '.kt', '.kts');
add('code', 'C#', '.cs');
add('code', 'C/C++', '.c', '.h', '.cc', '.cpp', '.hpp', '.cxx');
add('code', 'Ruby', '.rb', '.rake');
add('code', 'PHP', '.php');
add('code', 'Swift', '.swift');
add('code', 'Dart', '.dart');
add('code', 'Scala', '.scala');
add('code', 'Elixir', '.ex', '.exs');
add('code', 'Lua', '.lua');
add('code', 'Shell', '.sh', '.bash', '.zsh', '.fish', '.ps1');
add('code', 'SQL', '.sql');
add('code', 'GLSL/WGSL', '.glsl', '.vert', '.frag', '.wgsl');
add('code', 'Vue', '.vue');
add('code', 'Svelte', '.svelte');
add('code', 'Astro', '.astro');
add('markup', 'HTML', '.html', '.htm');
add('markup', 'CSS', '.css', '.scss', '.sass', '.less');
add('markup', 'Templates', '.ejs', '.hbs', '.pug', '.erb', '.jinja', '.j2', '.twig', '.liquid');
add('data', 'JSON', '.json', '.jsonc', '.json5', '.geojson');
add('data', 'YAML', '.yml', '.yaml');
add('data', 'TOML/INI', '.toml', '.ini', '.cfg', '.conf');
add('data', 'XML/SVG', '.xml', '.svg');
add('data', 'CSV/TSV', '.csv', '.tsv');
add('data', 'Protobuf/GraphQL', '.proto', '.graphql', '.gql', '.prisma');
add('docs', 'Markdown', '.md', '.mdx', '.rst', '.adoc', '.txt');

const TEST_DIR = /(^|\/)(tests?|__tests__|specs?|e2e|cypress|playwright|integration)(\/|$)/i;
const TEST_FILE = /(\.|_|-)(test|spec)\.[A-Za-z0-9]+$|^test_.*\.py$|_test\.(go|py|rb|exs)$|Tests?\.(java|kt|cs|swift)$|_spec\.rb$/;
const ENTRY_NAME = /^(main|index|app|server|cli|manage|__main__|wsgi|asgi|program|lib)\.[A-Za-z0-9]+$/i;
const CONFIG_NAME = /^(Dockerfile.*|docker-compose.*|compose\.ya?ml|Makefile|justfile|Procfile|Taskfile\.ya?ml|wrangler(\.[\w-]+)?\.(toml|jsonc?)|vercel\.json|netlify\.toml|fly\.toml|serverless\.ya?ml|tsconfig.*\.json|.*\.config\.[cm]?[jt]s|pyproject\.toml|setup\.py|setup\.cfg|tox\.ini|go\.mod|Cargo\.toml|pom\.xml|build\.gradle(\.kts)?|Gemfile|composer\.json|package\.json|deno\.jsonc?)$/;

function git(cwd, args) {
  try {
    return execFileSync('git', ['--no-optional-locks', ...args], { cwd, encoding: 'utf8', maxBuffer: 256 * 1024 * 1024, stdio: ['ignore', 'pipe', 'ignore'] });
  } catch { return null; }
}

function walk(root, rel = '', out = [], skipped = new Set()) {
  let entries;
  try { entries = readdirSync(join(root, rel), { withFileTypes: true }); } catch { return out; }
  for (const e of entries) {
    const p = rel ? `${rel}/${e.name}` : e.name;
    if (e.isSymbolicLink()) continue;
    if (e.isDirectory()) {
      if (SKIP_DIRS.has(e.name)) { skipped.add(p); continue; }
      walk(root, p, out, skipped);
    } else if (e.isFile()) out.push(p);
  }
  return out;
}

// Reads one file once. Returns line count and a few cheap content flags, or null when not opened.
function inspect(full, size) {
  if (size > MAX_BYTES) return { skipped: 'large' };
  let buf;
  try { buf = readFileSync(full); } catch { return { skipped: 'unreadable' }; }
  if (buf.subarray(0, 8000).includes(0)) return { skipped: 'binary' };
  let lines = 0;
  for (let i = 0; i < buf.length; i++) if (buf[i] === 10) lines++;
  if (buf.length && buf[buf.length - 1] !== 10) lines++;
  const head = buf.subarray(0, 600).toString('utf8');
  const text = buf.length < 400_000 ? buf.toString('utf8') : head;
  let longest = 0;
  if (lines) longest = Math.round(buf.length / lines);
  return {
    lines,
    avgLine: longest,
    shebang: head.startsWith('#!'),
    generated: /@generated|Code generated .* DO NOT EDIT|DO NOT EDIT|auto-?generated|automatically generated/i.test(head),
    pyMain: /^if __name__ == ['"]__main__['"]:/m.test(text),
    goMain: /^package main\b/m.test(text) && /^func main\(\)/m.test(text),
    text,
  };
}

function stripJsonComments(s) {
  return s.replace(/("(?:[^"\\]|\\.)*")|\/\/[^\n]*|\/\*[\s\S]*?\*\//g, (m, str) => str ?? '').replace(/,(\s*[}\]])/g, '$1');
}
function readJson(full) {
  try { return JSON.parse(stripJsonComments(readFileSync(full, 'utf8'))); } catch { return null; }
}
const clip = (s, n = 110) => (s.length > n ? s.slice(0, n - 3) + '...' : s);
const num = (n) => n.toLocaleString('en-US');

function profile(dirArg, opts) {
  const root = resolve(dirArg);
  const p = { root, mode: 'walk', notes: [] };

  // 1. inventory
  const inside = git(root, ['rev-parse', '--is-inside-work-tree']);
  const top = inside && git(root, ['rev-parse', '--show-toplevel']);
  let files;
  if (inside && inside.trim() === 'true') {
    p.mode = 'git';
    p.gitTop = top.trim();
    files = git(root, ['ls-files', '-z']).split('\0').filter(Boolean);
    const status = (git(root, ['status', '--porcelain']) ?? '').split('\n').filter(Boolean);
    p.untracked = status.filter((l) => l.startsWith('??')).length;
    p.modified = status.length - p.untracked;
  } else {
    const skipped = new Set();
    files = walk(root, '', [], skipped);
    p.skippedDirs = [...skipped].sort();
  }
  p.fileCount = files.length;

  const langs = new Map(); // language -> {kind, files, lines}
  const dirs = new Map(); // top-level -> {files, lines, code}
  const infix = new Map(); // a.<infix>.ext counts
  const unopened = { dotfile: 0, secretLike: 0, binary: 0, large: 0, unreadable: 0, lockfile: 0, missing: 0 };
  const texts = []; // {path, lines, lang, kind, avgLine}
  const flagged = { generated: [], shebang: [], pyMain: [], goMain: [], trackedOutput: 0 };
  const testFiles = [];
  const manifests = [];
  const configs = [];
  const htmlEntries = [];
  const fileSet = new Set(files);

  for (const rel of files) {
    const name = basename(rel);
    const topDir = rel.includes('/') ? rel.slice(0, rel.indexOf('/')) : '.';
    const d = dirs.get(topDir) ?? { files: 0, lines: 0, code: 0 };
    d.files++;
    dirs.set(topDir, d);
    const depth = rel.split('/').length - 1;
    if (CONFIG_NAME.test(name) && depth <= 3 && !OUTPUT_DIR.test(rel)) configs.push(rel);
    if (/(^|\/)\.github\/workflows\/[^/]+\.ya?ml$|(^|\/)\.gitlab-ci\.yml$|(^|\/)\.circleci\/config\.yml$|(^|\/)Jenkinsfile$|(^|\/)azure-pipelines\.yml$/.test(rel)) configs.push(rel);
    if (OUTPUT_DIR.test(rel)) flagged.trackedOutput++;
    const parts = name.split('.');
    if (parts.length >= 3 && parts[0] && /^[a-z]{1,12}$/.test(parts[parts.length - 2])) infix.set(parts[parts.length - 2], (infix.get(parts[parts.length - 2]) ?? 0) + 1);
    if (TEST_FILE.test(name) || TEST_DIR.test(dirname(rel))) testFiles.push(rel);

    if (name.startsWith('.')) { unopened.dotfile++; continue; }
    if (SECRET_NAME.test(name)) { unopened.secretLike++; continue; }
    if (LOCKFILES.has(name)) { unopened.lockfile++; continue; }
    const full = join(root, rel);
    let st;
    try { st = statSync(full); } catch { unopened.missing++; continue; }
    if (!st.isFile()) continue;
    const info = inspect(full, st.size);
    if (info.skipped) { unopened[info.skipped]++; continue; }
    const ext = extname(name).toLowerCase();
    const [lang, kind] = LANG[ext] ?? (name === 'Makefile' || name === 'Dockerfile' ? [name, 'data'] : ['other text', 'other']);
    const l = langs.get(lang) ?? { kind, files: 0, lines: 0 };
    l.files++; l.lines += info.lines;
    langs.set(lang, l);
    d.lines += info.lines;
    if (kind === 'code' || kind === 'markup') d.code += info.lines;
    texts.push({ path: rel, lines: info.lines, lang, kind, avgLine: info.avgLine });
    if (info.generated) flagged.generated.push(rel);
    if (info.shebang) flagged.shebang.push(rel);
    if (info.pyMain) flagged.pyMain.push(rel);
    if (info.goMain) flagged.goMain.push(rel);
    if (kind === 'markup' && /\.html?$/.test(ext) && !OUTPUT_DIR.test(rel)) {
      for (const m of info.text.matchAll(/<script\b[^>]*\bsrc=["']([^"']+)["']/g)) {
        if (/^(https?:)?\/\//.test(m[1])) continue;
        htmlEntries.push({ html: rel, src: m[1] });
      }
    }
  }

  p.unopened = unopened;
  const kindOrder = ['code', 'markup', 'data', 'docs', 'other'];
  p.languages = [...langs.entries()].map(([name, v]) => ({ name, ...v })).sort((a, b) => kindOrder.indexOf(a.kind) - kindOrder.indexOf(b.kind) || b.lines - a.lines);
  p.directories = [...dirs.entries()].map(([name, v]) => ({ name, ...v })).sort((a, b) => b.code - a.code || b.files - a.files);
  const sizeable = texts.filter((t) => t.kind === 'code' || t.kind === 'markup');
  p.largest = sizeable.sort((a, b) => b.lines - a.lines).slice(0, opts.top).map(({ path, lines, lang }) => ({ path, lines, lang }));
  p.longLineFiles = texts.filter((t) => t.kind === 'code' && t.lines >= 20 && t.avgLine >= 120).sort((a, b) => b.avgLine - a.avgLine).slice(0, 8).map(({ path, lines, avgLine }) => ({ path, lines, avgBytesPerLine: avgLine }));
  p.generated = flagged.generated.slice(0, opts.top);
  p.generatedCount = flagged.generated.length;
  p.trackedOutputFiles = flagged.trackedOutput;

  // 2. manifests and scripts
  const scriptFiles = new Map(); // file -> scripts that name it
  const entries = []; // {path, why}
  const addEntry = (path, why) => {
    if (!path) return;
    const seen = entries.find((e) => e.path === path);
    if (seen) { if (!seen.why.includes(why)) seen.why.push(why); return; }
    entries.push({ path, exists: fileSet.has(path) || existsSync(join(root, path)), why: [why] });
  };
  const norm = (base, target) => posix.normalize(posix.join(base === '.' ? '' : base, String(target).replace(/^\.\//, '').replace(/^\//, ''))).replace(/^\.\//, '');

  for (const rel of configs) {
    const name = basename(rel);
    const base = dirname(rel);
    const full = join(root, rel);
    if (name === 'package.json') {
      const j = readJson(full);
      if (!j) { manifests.push({ path: rel, type: 'npm', error: 'could not parse' }); continue; }
      const scripts = j.scripts ?? {};
      manifests.push({
        path: rel, type: 'npm', name: j.name ?? null, private: !!j.private, moduleType: j.type ?? 'commonjs',
        workspaces: Array.isArray(j.workspaces) ? j.workspaces : j.workspaces?.packages ?? null,
        engines: j.engines ?? null,
        scripts,
        dependencies: Object.keys(j.dependencies ?? {}),
        devDependencies: Object.keys(j.devDependencies ?? {}),
      });
      for (const key of ['main', 'module', 'browser', 'types']) if (typeof j[key] === 'string') addEntry(norm(base, j[key]), `${rel} "${key}"`);
      if (typeof j.bin === 'string') addEntry(norm(base, j.bin), `${rel} "bin"`);
      else if (j.bin) for (const [k, v] of Object.entries(j.bin)) addEntry(norm(base, v), `${rel} "bin.${k}"`);
      const walkExports = (x, key) => { if (typeof x === 'string') addEntry(norm(base, x), `${rel} "exports${key}"`); else if (x && typeof x === 'object') for (const [k, v] of Object.entries(x)) walkExports(v, k.startsWith('.') ? `[${k}]` : key); };
      if (j.exports) walkExports(j.exports, '');
      for (const [sname, cmd] of Object.entries(scripts)) {
        for (const tok of String(cmd).split(/[\s;&|()'"=]+/)) {
          if (!/[./]/.test(tok) || tok.startsWith('-')) continue;
          const target = norm(base, tok);
          if (fileSet.has(target)) { const s = scriptFiles.get(target) ?? []; s.push(sname); scriptFiles.set(target, s); }
        }
      }
    } else if (/^wrangler(\.[\w-]+)?\.(toml|jsonc?)$/.test(name) || name === 'deno.json' || name === 'deno.jsonc') {
      const text = readFileSync(full, 'utf8');
      const m = /^\s*"?main"?\s*[:=]\s*"([^"]+)"/m.exec(text);
      if (m) addEntry(norm(base, m[1]), `${rel} main`);
      manifests.push({ path: rel, type: 'deploy config' });
    } else if (name === 'pyproject.toml' || name === 'Cargo.toml') {
      const text = readFileSync(full, 'utf8');
      const nameM = /^\s*name\s*=\s*"([^"]+)"/m.exec(text);
      const sect = /^\[(?:project\.scripts|tool\.poetry\.scripts)\]\n([\s\S]*?)(?=^\[|\Z)/m.exec(text + '\n[');
      const scripts = {};
      if (sect) for (const m of sect[1].matchAll(/^\s*([A-Za-z0-9_.-]+)\s*=\s*"([^"]+)"/gm)) scripts[m[1]] = m[2];
      manifests.push({ path: rel, type: name === 'Cargo.toml' ? 'cargo' : 'python', name: nameM?.[1] ?? null, scripts });
      if (name === 'Cargo.toml') for (const cand of ['src/main.rs', 'src/lib.rs']) if (fileSet.has(norm(base, cand))) addEntry(norm(base, cand), `${rel} (cargo convention)`);
    } else if (name === 'go.mod') {
      const m = /^module\s+(\S+)/m.exec(readFileSync(full, 'utf8'));
      manifests.push({ path: rel, type: 'go', name: m?.[1] ?? null });
    } else if (name === 'Makefile' || name === 'justfile') {
      const targets = [...readFileSync(full, 'utf8').matchAll(/^([A-Za-z0-9][A-Za-z0-9_.-]*)\s*:(?!=)/gm)].map((m) => m[1]);
      manifests.push({ path: rel, type: name, targets: [...new Set(targets)].slice(0, 40) });
    } else if (/^Dockerfile/.test(name) || name === 'Procfile') {
      const lines = readFileSync(full, 'utf8').split('\n').filter((l) => (name === 'Procfile' ? /^\w+:/.test(l) : /^\s*(CMD|ENTRYPOINT)\b/i.test(l)));
      manifests.push({ path: rel, type: name === 'Procfile' ? 'Procfile' : 'Dockerfile', start: lines.map((l) => clip(l.trim(), 140)) });
    }
  }
  for (const h of htmlEntries) addEntry(norm(h.src.startsWith('/') ? '.' : dirname(h.html), h.src), `${h.html} <script src>`);
  for (const f of flagged.goMain) addEntry(f, 'package main with func main()');
  const standalone = new Map(); // directory -> files that start with #! or carry a Python __main__ guard
  for (const f of new Set([...flagged.pyMain, ...flagged.shebang])) { const d = dirname(f); standalone.set(d, [...(standalone.get(d) ?? []), basename(f)]); }
  p.standaloneScripts = [...standalone.entries()].map(([dir, names]) => ({ dir, files: names.length, examples: names.slice(0, 4) })).sort((a, b) => b.files - a.files).slice(0, 8);
  const named = new Set(entries.map((e) => e.path));
  const conventional = texts.filter((t) => t.kind === 'code' && ENTRY_NAME.test(basename(t.path)) && t.path.split('/').length <= 3 && !named.has(t.path) && !TEST_FILE.test(basename(t.path))).sort((a, b) => b.lines - a.lines).slice(0, 12);
  p.manifests = manifests;
  p.configFiles = [...new Set(configs)].sort();
  p.entryPoints = entries;
  p.entryPointsByName = conventional.map((t) => ({ path: t.path, lines: t.lines }));
  p.filesRunByScripts = [...scriptFiles.entries()].map(([path, scripts]) => ({ path, scripts: [...new Set(scripts)] })).sort((a, b) => b.scripts.length - a.scripts.length);

  // 3. tests and docs
  const testDirs = new Map();
  for (const t of testFiles) { const d = dirname(t); testDirs.set(d, (testDirs.get(d) ?? 0) + 1); }
  p.tests = { files: testFiles.length, directories: [...testDirs.entries()].sort((a, b) => b[1] - a[1]).slice(0, 10).map(([dir, n]) => ({ dir, files: n })) };
  p.nameInfixes = [...infix.entries()].filter(([k, n]) => n >= 3 && !['min', 'd', 'config', 'module'].includes(k)).sort((a, b) => b[1] - a[1]).slice(0, 10).map(([infixName, n]) => ({ infix: infixName, files: n }));
  p.docs = files.filter((f) => /^(readme|contributing|architecture|changelog|claude|agents|design|development|hacking)(\.[a-z]+)?$/i.test(basename(f)) && f.split('/').length <= 3).slice(0, 20);
  const docDirs = [...dirs.keys()].filter((d) => /^(docs?|documentation|adr|adrs|wiki)$/i.test(d));
  p.docDirs = docDirs.map((d) => ({ dir: d, files: dirs.get(d).files }));

  // 4. history
  if (p.mode === 'git') {
    const count = git(root, ['rev-list', '--count', 'HEAD']);
    if (count === null) p.notes.push('git history unavailable (no commits yet?)');
    else {
      const h = { commits: +count.trim() };
      h.shallow = (git(root, ['rev-parse', '--is-shallow-repository']) ?? '').trim() === 'true';
      h.head = (git(root, ['rev-parse', '--short', 'HEAD']) ?? '').trim();
      h.branch = (git(root, ['rev-parse', '--abbrev-ref', 'HEAD']) ?? '').trim();
      h.lastCommit = (git(root, ['log', '-1', '--format=%ad', '--date=short']) ?? '').trim();
      const firsts = (git(root, ['log', '--reverse', '--format=%ad', '--date=short']) ?? '').split('\n');
      h.firstCommit = firsts[0] ?? '';
      const authors = (git(root, ['shortlog', '-sn', 'HEAD']) ?? '').split('\n').filter(Boolean).map((l) => +l.trim().split(/\s+/)[0]);
      h.authors = authors.length;
      h.topAuthorShare = h.commits ? Math.round((authors[0] / h.commits) * 100) : 0;
      let window = `since ${opts.since}`;
      let log = git(root, ['log', `--since=${opts.since}`, '--name-only', '--format=%x01%h', '--', '.']) ?? '';
      let commitsInWindow = (log.match(/\x01/g) ?? []).length;
      if (commitsInWindow < 20 && h.commits > commitsInWindow) {
        log = git(root, ['log', '-n', '300', '--name-only', '--format=%x01%h', '--', '.']) ?? '';
        commitsInWindow = (log.match(/\x01/g) ?? []).length;
        window = `last ${commitsInWindow} commits (fewer than 20 commits ${window})`;
      }
      const churn = new Map();
      const dirChurn = new Map();
      const prefix = (git(root, ['rev-parse', '--show-prefix']) ?? '').trim();
      for (const line of log.split('\n')) {
        if (!line || line.startsWith('\x01')) continue;
        const rel = prefix && line.startsWith(prefix) ? line.slice(prefix.length) : line;
        churn.set(rel, (churn.get(rel) ?? 0) + 1);
        const topDir = rel.includes('/') ? rel.slice(0, rel.indexOf('/')) : '.';
        dirChurn.set(topDir, (dirChurn.get(topDir) ?? 0) + 1);
      }
      h.window = window;
      h.commitsInWindow = commitsInWindow;
      h.mostChanged = [...churn.entries()].filter(([f]) => !LOCKFILES.has(basename(f))).sort((a, b) => b[1] - a[1]).slice(0, opts.top).map(([path, commits]) => ({ path, commits, exists: fileSet.has(path) }));
      h.changesByDirectory = [...dirChurn.entries()].sort((a, b) => b[1] - a[1]).slice(0, 10).map(([dir, changes]) => ({ dir, changes }));
      h.recent = (git(root, ['log', '-n', '8', '--format=%ad %s', '--date=short']) ?? '').split('\n').filter(Boolean).map((l) => clip(l, 120));
      p.history = h;
    }
  }
  return p;
}

function print(p, opts) {
  const out = [];
  const say = (s = '') => out.push(s);
  const table = (rows, cols) => {
    if (!rows.length) return say('  (none)');
    const w = cols.map((c) => Math.max(c.h.length, ...rows.map((r) => String(c.v(r)).length)));
    say('  ' + cols.map((c, i) => (c.right ? c.h.padStart(w[i]) : c.h.padEnd(w[i]))).join('  '));
    for (const r of rows) say('  ' + cols.map((c, i) => (c.right ? String(c.v(r)).padStart(w[i]) : String(c.v(r)).padEnd(w[i]))).join('  ').trimEnd());
  };

  say(`REPOSITORY PROFILE  ${p.root}`);
  say(p.mode === 'git'
    ? `Inventory: ${num(p.fileCount)} files tracked by git (${p.modified} modified, ${p.untracked} untracked and not counted; ignored files not counted)`
    : `Inventory: ${num(p.fileCount)} files by directory walk (not a git repository; skipped: ${p.skippedDirs.length ? p.skippedDirs.slice(0, 8).join(', ') : 'nothing'})`);
  const u = p.unopened;
  say(`Not opened: ${u.binary} binary, ${u.dotfile} dotfiles, ${u.lockfile} lockfile${u.lockfile === 1 ? '' : 's'}, ${u.secretLike} key or credential files, ${u.large} over 5 MB, ${u.unreadable + u.missing} unreadable`);
  if (p.trackedOutputFiles) say(`Note: ${p.trackedOutputFiles} tracked files sit in build-output or vendor directories (dist, build, out, vendor...)`);
  say();

  say('LANGUAGES BY LINES (by file extension; code first)');
  table(p.languages.slice(0, 16), [{ h: 'language', v: (r) => r.name }, { h: 'kind', v: (r) => r.kind }, { h: 'files', v: (r) => num(r.files), right: true }, { h: 'lines', v: (r) => num(r.lines), right: true }]);
  say();

  say('TOP-LEVEL DIRECTORIES (by code and markup lines)');
  table(p.directories.slice(0, opts.top), [{ h: 'directory', v: (r) => r.name }, { h: 'files', v: (r) => num(r.files), right: true }, { h: 'text lines', v: (r) => num(r.lines), right: true }, { h: 'code lines', v: (r) => num(r.code), right: true }]);
  say();

  say('LARGEST CODE AND MARKUP FILES');
  table(p.largest, [{ h: 'lines', v: (r) => num(r.lines), right: true }, { h: 'file', v: (r) => r.path }]);
  if (p.longLineFiles.length) {
    say('  Long-line code files (average bytes per line; clip search output for these):');
    for (const f of p.longLineFiles) say(`    ${f.avgBytesPerLine} avg  ${f.path} (${num(f.lines)} lines)`);
  }
  if (p.generatedCount) say(`  Files with a generated-code header: ${p.generatedCount} (${p.generated.slice(0, 5).join(', ')}${p.generatedCount > 5 ? ', ...' : ''})`);
  say();

  say('MANIFESTS AND SCRIPTS');
  if (!p.manifests.length) say('  (none found within three levels)');
  for (const m of p.manifests) {
    if (m.type === 'npm') {
      say(`  ${m.path}  npm package ${m.name ?? '(unnamed)'}, type ${m.moduleType}${m.workspaces ? `, workspaces ${m.workspaces.join(' ')}` : ''}${m.error ? `, ${m.error}` : ''}`);
      const names = Object.keys(m.scripts ?? {});
      for (const s of names.slice(0, 30)) say(`    ${s.padEnd(Math.min(24, Math.max(...names.map((n) => n.length))))}  ${clip(String(m.scripts[s]))}`);
      if (names.length > 30) say(`    ... ${names.length - 30} more scripts`);
      if (m.dependencies?.length) say(`    dependencies (${m.dependencies.length}): ${clip(m.dependencies.join(' '), 160)}`);
      if (m.devDependencies?.length) say(`    devDependencies (${m.devDependencies.length}): ${clip(m.devDependencies.join(' '), 160)}`);
    } else if (m.targets) say(`  ${m.path}  targets: ${clip(m.targets.join(' '), 160)}`);
    else if (m.start) say(`  ${m.path}  ${m.start.join(' | ') || '(no CMD or ENTRYPOINT line)'}`);
    else {
      say(`  ${m.path}  ${m.type}${m.name ? ` ${m.name}` : ''}`);
      for (const [k, v] of Object.entries(m.scripts ?? {})) say(`    ${k} = ${v}`);
    }
  }
  const others = p.configFiles.filter((c) => !p.manifests.some((m) => m.path === c));
  if (others.length) say(`  Other config to read: ${clip(others.join(', '), 400)}`);
  say();

  say('ENTRY-POINT CANDIDATES');
  say('  Named by a manifest, config or HTML page:');
  if (!p.entryPoints.length) say('    (none)');
  for (const e of p.entryPoints.slice(0, 25)) say(`    ${e.path}${e.exists ? '' : '  [not in the inventory: built or missing]'}  <- ${e.why.join('; ')}`);
  if (p.filesRunByScripts.length) {
    say('  Files that manifest scripts run directly:');
    for (const f of p.filesRunByScripts.slice(0, opts.top)) say(`    ${f.path}  <- ${clip(f.scripts.join(', '), 80)}`);
    if (p.filesRunByScripts.length > opts.top) say(`    ... ${p.filesRunByScripts.length - opts.top} more`);
  }
  if (p.standaloneScripts.length) {
    say('  Standalone scripts (shebang line or Python __main__ guard):');
    for (const d of p.standaloneScripts) say(`    ${d.dir}/  ${d.files} file${d.files === 1 ? "" : "s"}, such as ${d.examples.join(', ')}`);
  }
  if (p.entryPointsByName.length) {
    say('  By file name only (a guess until a manifest, config or import confirms it):');
    for (const e of p.entryPointsByName) say(`    ${e.path} (${num(e.lines)} lines)`);
  }
  say();

  say('TESTS');
  say(`  ${p.tests.files} files match common test names or directories (*.test.*, *.spec.*, *_test.*, test_*.py, tests/, __tests__/, e2e/)`);
  for (const d of p.tests.directories) say(`    ${String(d.files).padStart(4)}  ${d.dir}`);
  if (p.nameInfixes.length) say(`  Repeated name infixes (name.<infix>.ext), which often mark a project convention: ${p.nameInfixes.map((i) => `${i.infix} (${i.files})`).join(', ')}`);
  say();

  say('DOCS');
  say(`  ${p.docs.length ? p.docs.join(', ') : '(no README or similar within two levels)'}`);
  for (const d of p.docDirs) say(`  ${d.dir}/  ${d.files} files`);
  say();

  if (p.history) {
    const h = p.history;
    say('HISTORY');
    say(`  ${num(h.commits)} commits on ${h.branch} (HEAD ${h.head}), ${h.firstCommit} to ${h.lastCommit}, ${h.authors} author name${h.authors === 1 ? '' : 's'}, top author ${h.topAuthorShare}% of commits${h.shallow ? '  [shallow clone: history is cut short]' : ''}`);
    say(`  Most-changed files, ${h.window}:`);
    for (const f of h.mostChanged) say(`    ${String(f.commits).padStart(4)}  ${f.path}${f.exists ? '' : '  [no longer tracked]'}`);
    say(`  Changes by top-level directory: ${h.changesByDirectory.map((d) => `${d.dir} ${d.changes}`).join(', ')}`);
    say('  Latest commits:');
    for (const l of h.recent) say(`    ${l}`);
    say();
  }
  for (const n of p.notes) say(`Note: ${n}`);
  say('LIMITS: counts and names only. No imports followed, no code run. Entry points, tests and');
  say('languages are matched by name and extension, so confirm each one in the code before relying on it.');
  console.log(out.join('\n'));
}

const args = process.argv.slice(2);
const opts = { top: 15, since: '12 months ago', json: false };
const dirs = [];
for (let i = 0; i < args.length; i++) {
  const a = args[i];
  if (a === '--json') opts.json = true;
  else if (a === '--top' && /^\d+$/.test(args[i + 1] ?? '')) opts.top = +args[++i];
  else if (a === '--since' && args[i + 1]) opts.since = args[++i];
  else if (a.startsWith('--')) { dirs.length = 0; dirs.push(null); break; }
  else dirs.push(a);
}
if (dirs.length !== 1 || dirs[0] === null) {
  console.error('usage: node repo-profile.mjs <repo-dir> [--top 15] [--since "12 months ago"] [--json]');
  process.exit(2);
}
if (!existsSync(dirs[0]) || !statSync(dirs[0]).isDirectory()) {
  console.error(`not a directory: ${dirs[0]}`);
  process.exit(2);
}
const result = profile(dirs[0], opts);
if (opts.json) console.log(JSON.stringify(result, null, 2));
else print(result, opts);
