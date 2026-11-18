#!/usr/bin/env node
// Report what an npm project declares versus what its lockfile pins. Node standard
// library only. Read-only, no network.
//
//   node lock-report.mjs <project-dir> [--json]
//
// Reads <project-dir>/package.json and <project-dir>/package-lock.json
// (lockfileVersion 2 or 3) and, when present, the version field of each direct
// dependency under node_modules. Prints:
//   1. direct dependencies: declared range, what the range allows, locked version,
//      installed version, and drift between the three
//   2. peer constraints: which packages in the tree restrict the version of another
//   3. companion type packages (@types/x next to x) whose versions disagree
//   4. packages present in more than one version
//   5. packages with install scripts, deprecated packages, non-registry sources
//   6. runtime pins (engines, packageManager, version files) and the engine ranges
//      the tree asks for
//
// It cannot see: the latest published versions, advisories, changelogs, how the
// code uses a package, pnpm, yarn or bun lockfiles, or workspace members other than
// the root. Ranges it cannot evaluate (hyphen ranges, tags, git and file sources)
// are printed as "not evaluated", never as satisfied.
//
// Exit 0: report printed. Exit 1: report printed and the lockfile does not match the
// manifest. Exit 2: bad usage or unreadable files.

import { readFileSync, existsSync } from 'node:fs';
import { join, resolve } from 'node:path';

const USAGE = 'usage: node lock-report.mjs <project-dir> [--json]';
const args = process.argv.slice(2);
const asJson = args.includes('--json');
const dirs = args.filter((a) => !a.startsWith('--'));
if (dirs.length !== 1 || args.some((a) => a.startsWith('--') && a !== '--json')) fail(USAGE);

function fail(message) {
  console.error(message);
  process.exit(2);
}

function readJson(path) {
  if (!existsSync(path)) fail(`not found: ${path}`);
  try { return JSON.parse(readFileSync(path, 'utf8')); } catch (e) { fail(`cannot parse ${path}: ${e.message}`); }
}

const root = resolve(dirs[0]);
const manifest = readJson(join(root, 'package.json'));
const lock = readJson(join(root, 'package-lock.json'));
const packages = lock.packages;
if (!packages || !(lock.lockfileVersion >= 2)) {
  fail(`package-lock.json has lockfileVersion ${lock.lockfileVersion ?? 'unknown'}; this script reads version 2 or 3 (regenerate with a current npm)`);
}

// ---- a small semver reader: enough for ^ ~ comparators, x-ranges, AND and OR ----

function parseVersion(text) {
  const m = /^v?(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?(?:\+.*)?$/.exec(String(text).trim());
  return m ? { n: [+m[1], +m[2], +m[3]], pre: m[4] || '' } : null;
}

function compare(a, b) {
  for (let i = 0; i < 3; i++) if (a.n[i] !== b.n[i]) return a.n[i] < b.n[i] ? -1 : 1;
  if (a.pre === b.pre) return 0;
  if (!a.pre) return 1;
  if (!b.pre) return -1;
  return a.pre < b.pre ? -1 : 1;
}

// One comparator such as ^1.2.3, ~1.2, >=1.0.0, 1.x or 1.2.3 -> [low, highExclusive], or null.
function bounds(token) {
  const m = /^(\^|~|>=|<=|>|<|=)?\s*v?(\d+|[xX*])(?:\.(\d+|[xX*]))?(?:\.(\d+|[xX*]))?(?:-([0-9A-Za-z.-]+))?$/.exec(token);
  if (!m) return null;
  const op = m[1] || '';
  const part = (s) => (s === undefined || /[xX*]/.test(s) ? null : +s);
  const [maj, min, pat] = [part(m[2]), part(m[3]), part(m[4])];
  const v = (a, b, c, pre = '') => ({ n: [a, b, c], pre });
  const INF = v(Infinity, 0, 0);
  if (maj === null) return [v(0, 0, 0), INF];
  const low = v(maj, min ?? 0, pat ?? 0, m[5] || '');
  const nextOfPartial = min === null ? v(maj + 1, 0, 0) : pat === null ? v(maj, min + 1, 0) : null;
  if (op === '^') {
    if (maj > 0 || min === null) return [low, v(maj + 1, 0, 0)];
    if (min > 0 || pat === null) return [low, v(0, min + 1, 0)];
    return [low, v(0, 0, pat + 1)];
  }
  if (op === '~') return [low, min === null ? v(maj + 1, 0, 0) : v(maj, min + 1, 0)];
  if (op === '>=') return [low, INF];
  if (op === '>') return [nextOfPartial ?? { ...low, gt: true }, INF];
  if (op === '<') return [v(0, 0, 0), low];
  if (op === '<=') return [v(0, 0, 0), nextOfPartial ?? { ...low, inclusive: true }];
  return [low, nextOfPartial ?? { ...low, inclusive: true }];
}

// true, false, or null when the range is outside what this reader understands.
function satisfies(version, range) {
  const ver = parseVersion(version);
  if (!ver || typeof range !== 'string') return null;
  const text = range.trim();
  if (text === '' || text === '*' || text === 'x') return true;
  let unknown = false;
  for (const alt of text.split('||')) {
    const tokens = alt.trim().replace(/(\^|~|>=|<=|>|<|=)\s+/g, '$1').split(/\s+/).filter(Boolean);
    if (tokens.includes('-')) { unknown = true; continue; }
    let ok = true;
    for (const token of tokens) {
      const b = bounds(token);
      if (!b) { ok = null; break; }
      const [low, high] = b;
      const aboveLow = low.gt ? compare(ver, low) > 0 : compare(ver, low) >= 0;
      const belowHigh = high.inclusive ? compare(ver, high) <= 0 : compare(ver, high) < 0;
      if (!(aboveLow && belowHigh)) { ok = false; break; }
    }
    if (ok === null) unknown = true;
    else if (ok) return true;
  }
  return unknown ? null : false;
}

function classifyRange(range) {
  const r = String(range).trim();
  if (/^npm:/.test(r)) return 'alias of another package';
  if (/^(git\+|git:|github:|https?:|file:|link:|workspace:)|^[\w.-]+\/[\w.-]+(#.*)?$/.test(r)) return 'non-registry source';
  if (r === '' || r === '*' || r === 'x' || r === 'latest') return 'any version, majors included';
  if (/^[a-z][\w.-]*$/i.test(r)) return `dist-tag "${r}", moves without notice`;
  if (r.includes('||')) return 'several ranges';
  if (/^v?\d+\.\d+\.\d+(-[0-9A-Za-z.-]+)?$/.test(r)) return 'exact pin';
  if (/^(>=|>)/.test(r) && !/</.test(r)) return 'no upper bound, majors included';
  const m = /^(\^|~)\s*v?(\d+)(?:\.(\d+))?(?:\.(\d+))?/.exec(r);
  if (m && m[1] === '^') {
    if (m[2] !== '0' || m[3] === undefined) return 'minor and patch';
    if (m[3] !== '0' || m[4] === undefined) return 'patch only (caret on 0.x)';
    return 'one version (caret on 0.0.x)';
  }
  if (m && m[1] === '~') return m[3] === undefined ? 'minor and patch' : 'patch only';
  if (/^\d+(\.[xX*])?(\.[xX*])?$/.test(r)) return 'minor and patch';
  if (/^\d+\.\d+(\.[xX*])?$/.test(r)) return 'patch only';
  return 'custom range';
}

// ---- walk the lockfile ----

const nameOf = (path) => path.slice(path.lastIndexOf('node_modules/') + 'node_modules/'.length);
const entries = Object.entries(packages).filter(([path, p]) => path.includes('node_modules/') && !p.link);

// Resolve a dependency name as Node would from a package at `fromPath`.
function resolveFrom(fromPath, name) {
  let base = fromPath;
  for (;;) {
    const candidate = (base ? base + '/' : '') + 'node_modules/' + name;
    if (packages[candidate]) return packages[candidate];
    const cut = base.lastIndexOf('/node_modules/');
    if (cut === -1) {
      if (base === '') return null;
      base = '';
    } else base = base.slice(0, cut);
  }
}

const rootEntry = packages[''] || {};
const GROUPS = ['dependencies', 'devDependencies', 'optionalDependencies', 'peerDependencies'];
const direct = [];
let outOfSync = false;
for (const group of GROUPS) {
  for (const [name, range] of Object.entries(manifest[group] || {})) {
    const locked = packages['node_modules/' + name];
    const lockRange = rootEntry[group]?.[name];
    const installedPath = join(root, 'node_modules', name, 'package.json');
    let installed = null;
    if (existsSync(installedPath)) { try { installed = JSON.parse(readFileSync(installedPath, 'utf8')).version ?? null; } catch { installed = null; } }
    const notes = [];
    if (lockRange !== range) { notes.push(`lockfile was written for "${lockRange ?? 'nothing'}"`); outOfSync = true; }
    if (!locked && group !== 'peerDependencies' && group !== 'optionalDependencies') { notes.push('not in lockfile'); outOfSync = true; }
    const fits = locked ? satisfies(locked.version, range) : null;
    if (locked && fits === false) { notes.push('locked version is outside the declared range'); outOfSync = true; }
    if (locked && installed && installed !== locked.version) notes.push(`node_modules has ${installed}, run a clean install`);
    direct.push({ name, group, range, allows: classifyRange(range), locked: locked?.version ?? null, installed, rangeCheck: fits === null ? 'not evaluated' : fits ? 'ok' : 'outside', notes });
  }
}
const directNames = new Set(direct.map((d) => d.name));

const peers = [];
let optionalPeersAbsent = 0;
for (const [path, p] of entries) {
  for (const [peer, range] of Object.entries(p.peerDependencies || {})) {
    const target = resolveFrom(path, peer);
    const optional = Boolean(p.peerDependenciesMeta?.[peer]?.optional);
    if (!target) {
      if (optional) optionalPeersAbsent++;
      else peers.push({ package: nameOf(path), version: p.version, peer, range, found: null, status: 'missing' });
      continue;
    }
    const fits = satisfies(target.version, range);
    peers.push({ package: nameOf(path), version: p.version, peer, range, found: target.version, status: fits === null ? 'not evaluated' : fits ? 'ok' : 'violated', direct: directNames.has(peer) });
  }
}

const typePairs = [];
for (const d of direct) {
  if (!d.name.startsWith('@types/') || !d.locked) continue;
  const bare = d.name.slice('@types/'.length).replace(/^(.+)__(.+)$/, '@$1/$2');
  const lib = bare === 'node' ? null : direct.find((x) => x.name === bare);
  if (!lib?.locked) continue;
  const [a, b] = [parseVersion(d.locked), parseVersion(lib.locked)];
  if (!a || !b) continue;
  const same = a.n[0] === b.n[0] && (a.n[0] > 0 || a.n[1] === b.n[1]);
  typePairs.push({ types: d.name, typesVersion: d.locked, library: lib.name, libraryVersion: lib.locked, aligned: same });
}

const byName = new Map();
for (const [path, p] of entries) {
  const name = p.name ?? nameOf(path); // an alias is installed under another folder name
  if (!byName.has(name)) byName.set(name, new Map());
  const versions = byName.get(name);
  if (!versions.has(p.version)) versions.set(p.version, []);
  versions.get(p.version).push(path);
}
const duplicates = [...byName].filter(([, v]) => v.size > 1)
  .map(([name, v]) => ({ name, versions: [...v].map(([version, paths]) => ({ version, paths })) }));

const installScripts = entries.filter(([, p]) => p.hasInstallScript).map(([path, p]) => ({ name: nameOf(path), version: p.version, optional: Boolean(p.optional) }));
const deprecated = entries.filter(([, p]) => p.deprecated).map(([path, p]) => ({ name: nameOf(path), version: p.version, message: String(p.deprecated) }));
const nonRegistry = entries.filter(([, p]) => p.resolved && !/^https:\/\/registry\.(npmjs\.org|yarnpkg\.com)\//.test(p.resolved))
  .map(([path, p]) => ({ name: nameOf(path), version: p.version, resolved: p.resolved }));

const engineRanges = new Map();
const engineExcludes = [];
for (const [path, p] of entries) {
  const range = Array.isArray(p.engines) ? null : p.engines?.node;
  if (!range) continue;
  if (!engineRanges.has(range)) engineRanges.set(range, []);
  engineRanges.get(range).push(nameOf(path));
  if (satisfies(process.version, range) === false) engineExcludes.push({ name: nameOf(path), version: p.version, range });
}
const versionFiles = ['.nvmrc', '.node-version', '.tool-versions', '.npmrc'].filter((f) => existsSync(join(root, f)));
const runtime = {
  engines: manifest.engines ?? null,
  packageManager: manifest.packageManager ?? null,
  volta: manifest.volta ?? null,
  overrides: manifest.overrides ?? null,
  versionFiles,
  nodeRunningThisScript: process.version,
  engineRanges: [...engineRanges].map(([range, names]) => ({ range, count: names.length, example: names[0] })).sort((a, b) => b.count - a.count),
  excludedByRunningNode: engineExcludes,
};

const report = {
  project: manifest.name ?? null, lockfileVersion: lock.lockfileVersion, packagesInTree: entries.length,
  nodeModulesPresent: existsSync(join(root, 'node_modules')), lockMatchesManifest: !outOfSync,
  direct, peers, optionalPeersAbsent, typePairs, duplicates, installScripts, deprecated, nonRegistry, runtime,
};

if (asJson) {
  console.log(JSON.stringify(report, null, 2));
  process.exit(outOfSync ? 1 : 0);
}

// ---- text output ----

const pad = (s, n) => (String(s).length >= n ? String(s) + ' ' : String(s).padEnd(n));
const out = (line = '') => console.log(line);
const section = (title) => { out(); out(title); };

out(`${report.project ?? '(unnamed)'}: ${direct.length} direct dependencies, ${entries.length} packages in the tree, lockfileVersion ${lock.lockfileVersion}`);
out(`lockfile matches manifest: ${outOfSync ? 'NO (see notes below; regenerate with the package manager, never by hand)' : 'yes'}`);
out(`node_modules: ${report.nodeModulesPresent ? 'present, installed versions compared' : 'absent, installed versions not compared'}`);

section('Direct dependencies');
const w = Math.max(...direct.map((d) => d.name.length), 7) + 2;
out(`  ${pad('package', w)}${pad('declared', 14)}${pad('locked', 12)}${pad('installed', 12)}range allows`);
for (const d of direct) {
  const tag = d.group === 'dependencies' ? '' : ` [${d.group.replace('Dependencies', '')}]`;
  out(`  ${pad(d.name, w)}${pad(d.range, 14)}${pad(d.locked ?? '-', 12)}${pad(d.installed ?? '-', 12)}${d.allows}${tag}`);
  for (const note of d.notes) out(`  ${pad('', w)}! ${note}`);
}

section('Peer constraints (who restricts whose version)');
const shown = peers.filter((p) => p.status !== 'ok' || p.direct);
if (shown.length === 0) out('  none on direct dependencies, none violated');
for (const p of shown) {
  out(`  ${p.package}@${p.version} needs ${p.peer} ${p.range} -> ${p.found ? `tree has ${p.found}` : 'not in tree'} (${p.status})`);
}
if (optionalPeersAbsent) out(`  ${optionalPeersAbsent} optional peers are absent, which is allowed`);

section('Type packages next to their library');
if (typePairs.length === 0) out('  no @types package is declared next to its library');
for (const t of typePairs) out(`  ${t.types}@${t.typesVersion} with ${t.library}@${t.libraryVersion}: ${t.aligned ? 'aligned' : 'MISMATCH, the types describe a different release'}`);

section('Packages present in more than one version');
if (duplicates.length === 0) out('  none');
for (const d of duplicates) {
  out(`  ${d.name}: ${d.versions.map((v) => v.version).join(', ')}`);
  for (const v of d.versions) out(`    ${v.version} at ${v.paths.slice(0, 3).join(', ')}${v.paths.length > 3 ? ` and ${v.paths.length - 3} more` : ''}`);
}

section('Install scripts, deprecations, non-registry sources');
out(`  install scripts: ${installScripts.length ? installScripts.map((p) => `${p.name}@${p.version}${p.optional ? ' (optional)' : ''}`).join(', ') : 'none'}`);
out(`  deprecated: ${deprecated.length ? '' : 'none recorded in the lockfile'}`);
for (const p of deprecated) out(`    ${p.name}@${p.version}: ${p.message.slice(0, 140)}`);
out(`  non-registry sources: ${nonRegistry.length ? '' : 'none'}`);
for (const p of nonRegistry) out(`    ${p.name}@${p.version}: ${p.resolved}`);

section('Runtime');
out(`  engines in package.json: ${runtime.engines ? JSON.stringify(runtime.engines) : 'none declared'}`);
out(`  packageManager: ${runtime.packageManager ?? 'not set'}${runtime.volta ? `; volta: ${JSON.stringify(runtime.volta)}` : ''}`);
out(`  version files: ${versionFiles.length ? versionFiles.join(', ') : 'none (.nvmrc, .node-version, .tool-versions, .npmrc looked for)'}`);
out(`  overrides: ${runtime.overrides ? JSON.stringify(runtime.overrides) : 'none'}`);
out(`  node ranges asked for by the tree (${runtime.engineRanges.length} distinct):`);
for (const e of runtime.engineRanges.slice(0, 8)) out(`    ${pad(e.range, 34)} ${e.count} package${e.count === 1 ? '' : 's'}, e.g. ${e.example}`);
if (runtime.engineRanges.length > 8) out(`    and ${runtime.engineRanges.length - 8} more ranges (use --json)`);
out(`  excluded by the node running this script (${process.version}): ${engineExcludes.length ? engineExcludes.map((e) => `${e.name}@${e.version} wants ${e.range}`).join('; ') : 'none'}`);

out();
out('Not covered: latest versions, advisories, changelogs and usage in code. Run the package manager for those.');
process.exit(outOfSync ? 1 : 0);
