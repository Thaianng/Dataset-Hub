#!/usr/bin/env node
// List cleanup candidates in a source tree. Node standard library only. Read-only.
//
//   node cleanup-candidates.mjs <dir> [--top <n>] [--json]
//
// Reports two things:
//   1. JS/TS files that no other file under <dir> imports by a relative path,
//      with the number of other files that mention the file's name at all.
//   2. The largest source files by line count (any common language).
//
// It reads imports with regular expressions, not a parser. It resolves relative
// specifiers only: path aliases, package self-references and workspace imports
// are not followed, and files loaded by a computed path, by a framework
// convention or from outside <dir> look unimported. Every line of output is a
// candidate to check, never proof that a file is dead.
//
// Exit 0: listing printed. Exit 2: bad usage or unreadable directory.

import { readFileSync, readdirSync, statSync, existsSync } from 'node:fs';
import { join, resolve, relative, dirname, basename, extname, sep } from 'node:path';

const USAGE = 'usage: node cleanup-candidates.mjs <dir> [--top <n>] [--json]';

const SKIP_DIRS = new Set([
  'node_modules', '.git', 'dist', 'build', 'out', 'coverage', 'vendor', 'target', '__pycache__',
  '.next', '.nuxt', '.svelte-kit', '.turbo', '.cache', '.venv', 'venv', '.tox', '.idea', '.vscode',
]);
const SKIP_FILES = new Set(['package-lock.json', 'pnpm-lock.yaml', 'yarn.lock', 'bun.lockb', 'Cargo.lock', 'go.sum', 'poetry.lock', 'uv.lock']);
const JS_EXT = ['.ts', '.tsx', '.mts', '.cts', '.js', '.jsx', '.mjs', '.cjs'];
const GRAPH_EXT = new Set([...JS_EXT, '.vue', '.svelte', '.astro']);
const SOURCE_EXT = new Set([
  ...GRAPH_EXT, '.py', '.go', '.rs', '.java', '.kt', '.rb', '.php', '.cs', '.swift', '.c', '.h', '.cc', '.cpp', '.hpp', '.scala', '.dart', '.lua', '.sh',
]);
const MAX_TEXT_BYTES = 1024 * 1024;
const MAX_MENTION_FILES = 20000;

function fail(message) {
  console.error(message);
  console.error(USAGE);
  process.exit(2);
}

function parseArgs(argv) {
  let dir = null;
  let top = 15;
  let json = false;
  for (let i = 0; i < argv.length; i++) {
    const arg = argv[i];
    if (arg === '--help' || arg === '-h') { console.log(USAGE); process.exit(0); }
    else if (arg === '--json') json = true;
    else if (arg === '--top') {
      top = Number(argv[++i]);
      if (!Number.isInteger(top) || top < 1) fail('--top needs a positive integer');
    } else if (arg.startsWith('--')) fail(`unknown argument: ${arg}`);
    else if (dir === null) dir = arg;
    else fail('only one directory is accepted');
  }
  if (dir === null) fail('no directory given');
  return { dir: resolve(dir), top, json };
}

function walk(dir, found = []) {
  let entries;
  try { entries = readdirSync(dir, { withFileTypes: true }); } catch { return found; }
  for (const entry of entries) {
    const full = join(dir, entry.name);
    if (entry.isSymbolicLink()) continue; // do not follow links out of the tree or into loops
    if (entry.isDirectory()) { if (!SKIP_DIRS.has(entry.name)) walk(full, found); }
    else if (entry.isFile() && !SKIP_FILES.has(entry.name)) found.push(full);
  }
  return found;
}

function readText(file) {
  try {
    if (statSync(file).size > MAX_TEXT_BYTES) return null;
    const buffer = readFileSync(file);
    if (buffer.subarray(0, 1024).includes(0)) return null; // binary
    return buffer.toString('utf8');
  } catch { return null; }
}

// Module specifiers written as string literals. Matches inside comments and strings count
// too, which can only hide a candidate, never invent one.
const SPECIFIER_PATTERNS = [
  /\bimport\s*(?:[^'"`();]*?\bfrom\s*)?['"]([^'"\n]+)['"]/g, // import x from 'y'; import 'y'
  /\bexport\s*[^'"`;]*?\bfrom\s*['"]([^'"\n]+)['"]/g,          // export { x } from 'y'
  /\brequire\s*\(\s*['"`]([^'"`\n$]+)['"`]\s*\)/g,            // require('y')
  /\bimport\s*\(\s*['"`]([^'"`\n$]+)['"`]/g,                  // import('y')
];
// import(x), import(`./${x}`), require(x): the target cannot be read from the text.
const COMPUTED_LOAD = /\b(?:import|require)\s*\(\s*(?:`[^`\n]*\$\{|[A-Za-z_$][\w$.]*\s*[),+])/;

function specifiersOf(text) {
  const found = [];
  for (const pattern of SPECIFIER_PATTERNS) {
    for (const match of text.matchAll(pattern)) found.push(match[1]);
  }
  return found;
}

function resolveRelative(fromFile, specifier, graphFiles) {
  const base = resolve(dirname(fromFile), specifier.split('?')[0].split('#')[0]);
  const candidates = [base];
  for (const ext of GRAPH_EXT) candidates.push(base + ext);
  for (const ext of JS_EXT) candidates.push(join(base, 'index' + ext));
  // TypeScript sources are imported with the emitted extension: './a.js' means a.ts or a.tsx.
  const emitted = /\.([cm]?)jsx?$/.exec(base);
  if (emitted) {
    const stem = base.slice(0, -emitted[0].length);
    candidates.push(`${stem}.${emitted[1]}ts`, `${stem}.tsx`, `${stem}.ts`);
  }
  return candidates.find((candidate) => graphFiles.has(candidate)) ?? null;
}

function countLines(text) {
  if (text === '') return 0;
  return text.split('\n').length - (text.endsWith('\n') ? 1 : 0);
}

function escapeRegExp(text) {
  return text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

// A looser test than import resolution: does any other file name this one at all?
// "name.ext" anywhere, or "name" at the end of a quoted or slash-separated path.
function mentionPattern(file) {
  const ext = extname(file);
  let stem = basename(file, ext);
  if (stem.endsWith('.d')) stem = stem.slice(0, -2);
  if (stem === 'index') {
    const folder = basename(dirname(file));
    return { literal: folder, regex: new RegExp(`[/'"\`]${escapeRegExp(folder)}(?:/index(?:\\.[cm]?[jt]sx?)?)?/?['"\`]`) };
  }
  const fileName = '(?<![\\w$-])' + escapeRegExp(stem) + '\\.[cm]?[jt]sx?(?![\\w$])';
  const exact = '(?<![\\w$-])' + escapeRegExp(basename(file)) + '(?![\\w$])';
  return { literal: stem, regex: new RegExp(`${fileName}|${exact}|[/'"\`]${escapeRegExp(stem)}['"\`]`) };
}

// Test, spec and story files are loaded by their runner from a name pattern, so nothing imports them.
const RUNNER_LOADED = /\.(test|spec|stories|bench)\.[cm]?[jt]sx?$|(^|\/)__tests__\//;

function hintFor(rel) {
  const name = basename(rel);
  const hints = [];
  if (/(^|\/)(__mocks__|tests?|e2e|fixtures)\//.test(rel)) hints.push('test or fixture folder');
  if (/\.config\.[cm]?[jt]s$/.test(name) || /^\.[\w-]+rc\.[cm]?js$/.test(name)) hints.push('config file');
  if (/\.d\.[cm]?ts$/.test(name)) hints.push('type declarations');
  if (/(^|\/)(pages|app|routes|api|migrations|commands|plugins|scripts|bin)\//.test(rel)) hints.push('convention or entry folder');
  return hints;
}

const { dir, top, json } = parseArgs(process.argv.slice(2));
if (!existsSync(dir) || !statSync(dir).isDirectory()) fail(`not a directory: ${dir}`);

const toRel = (file) => relative(dir, file).split(sep).join('/');
const allFiles = walk(dir);
const graphFiles = new Set(allFiles.filter((file) => GRAPH_EXT.has(extname(file))));
const textCache = new Map();
const textOf = (file) => {
  if (!textCache.has(file)) textCache.set(file, readText(file));
  return textCache.get(file);
};

// 1. Import graph over relative specifiers.
const imported = new Set();
const computedLoaders = [];
let unresolvedRelative = 0;
for (const file of graphFiles) {
  const text = textOf(file);
  if (text === null) continue;
  if (COMPUTED_LOAD.test(text)) computedLoaders.push(toRel(file));
  for (const specifier of specifiersOf(text)) {
    if (!specifier.startsWith('.')) continue;
    const target = resolveRelative(file, specifier, graphFiles);
    if (target === null) unresolvedRelative++;
    else if (target !== file) imported.add(target);
  }
}

const notImported = [...graphFiles].filter((file) => !imported.has(file)).sort();
const unimportedFiles = notImported.filter((file) => !RUNNER_LOADED.test(toRel(file)));
const runnerLoaded = notImported.length - unimportedFiles.length;
const mentionCheck = allFiles.length <= MAX_MENTION_FILES;
if (!mentionCheck) console.error(`note: ${allFiles.length} files, name-mention check skipped (limit ${MAX_MENTION_FILES}); run on a subfolder`);

// Word index over every readable file, built once, so the mention check does not rescan the tree per candidate.
const mentionCache = new Map();
let tokenIndex = null;
function filesByToken() {
  if (tokenIndex !== null) return tokenIndex;
  tokenIndex = new Map();
  for (const file of allFiles) {
    const text = textOf(file);
    if (text === null) continue;
    for (const token of new Set(text.match(/[\w$-]+/g) ?? [])) {
      const list = tokenIndex.get(token);
      if (list) list.push(file); else tokenIndex.set(token, [file]);
    }
  }
  return tokenIndex;
}

const unimported = unimportedFiles.map((file) => {
  const text = textOf(file);
  const entry = { path: toRel(file), lines: text === null ? null : countLines(text), mentionedIn: null, hints: hintFor(toRel(file)) };
  if (mentionCheck) {
    const { literal, regex } = mentionPattern(file);
    const token = (literal.match(/[\w$-]+/g) ?? []).sort((a, b) => b.length - a.length)[0];
    // Files with the same name share one pattern, so scan for each pattern once.
    if (!mentionCache.has(regex.source)) {
      const pool = token ? (filesByToken().get(token) ?? []) : allFiles;
      mentionCache.set(regex.source, pool.filter((other) => regex.test(textOf(other) ?? '')));
    }
    entry.mentionedIn = mentionCache.get(regex.source).filter((other) => other !== file).map(toRel);
  }
  return entry;
});
// Strongest candidates first: nothing names the file, no hint explains it, larger before smaller.
unimported.sort((a, b) =>
  ((a.mentionedIn?.length ?? 0) - (b.mentionedIn?.length ?? 0)) ||
  (a.hints.length - b.hints.length) ||
  ((b.lines ?? 0) - (a.lines ?? 0)) ||
  a.path.localeCompare(b.path));

// 2. Largest source files.
const largest = allFiles
  .filter((file) => SOURCE_EXT.has(extname(file)) && !/\.min\.|\.d\.[cm]?ts$/.test(basename(file)))
  .map((file) => ({ file, text: textOf(file) }))
  .filter(({ text }) => text !== null)
  .map(({ file, text }) => ({ path: toRel(file), lines: countLines(text) }))
  .sort((a, b) => b.lines - a.lines || a.path.localeCompare(b.path))
  .slice(0, top);

const result = {
  root: dir,
  filesScanned: allFiles.length,
  importGraphFiles: graphFiles.size,
  unresolvedRelativeImports: unresolvedRelative,
  computedLoaders: computedLoaders.sort(),
  runnerLoadedSkipped: runnerLoaded,
  unimported,
  largest,
};

if (json) {
  console.log(JSON.stringify(result, null, 2));
} else {
  console.log(`Scanned ${result.filesScanned} files under ${dir}; ${result.importGraphFiles} are in the JS/TS import graph.`);
  console.log('');
  console.log(`Files with no inbound relative import: ${unimported.length} (JS/TS only; candidates to check, not proof)`);
  if (unimported.length) console.log('  lines  named in  path');
  for (const entry of unimported) {
    const named = entry.mentionedIn === null ? '?' : String(entry.mentionedIn.length);
    const where = entry.mentionedIn?.length ? `  <- ${entry.mentionedIn.slice(0, 3).join(', ')}${entry.mentionedIn.length > 3 ? ', ...' : ''}` : '';
    const hints = entry.hints.length ? `  [${entry.hints.join('; ')}]` : '';
    console.log(`  ${String(entry.lines ?? '?').padStart(5)}  ${named.padStart(8)}  ${entry.path}${hints}${where}`);
  }
  if (runnerLoaded) console.log(`  (${runnerLoaded} test, spec, story and bench files left out: their runner loads them by name pattern)`);
  console.log('');
  if (computedLoaders.length) {
    console.log(`Files that load modules by a computed path: ${computedLoaders.length} (their targets are invisible to this script)`);
    for (const path of result.computedLoaders.slice(0, 20)) console.log(`  ${path}`);
    if (computedLoaders.length > 20) console.log(`  ... and ${computedLoaders.length - 20} more (use --json for all)`);
    console.log('');
  }
  if (unresolvedRelative) {
    console.log(`Relative imports that resolved to no file in the tree: ${unresolvedRelative} (assets, generated files or broken paths)`);
    console.log('');
  }
  console.log(`Largest source files: top ${largest.length}`);
  if (largest.length) console.log('  lines  path');
  for (const entry of largest) console.log(`  ${String(entry.lines).padStart(5)}  ${entry.path}`);
}
