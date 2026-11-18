#!/usr/bin/env node
// floor-guard.mjs: reports changes that lower the quality bar instead of meeting it.
// It reads the diff between a base ref and the working tree (plus untracked files) and
// looks for silenced checkers, weakened tests, unfinished stubs, and edits to the
// quality-bar file. Node standard library only.
//
// Usage: node floor-guard.mjs [--base <ref>] [--bar <file>] [--ignore <path-prefix>]...
// Exit:  0 clean, 1 findings, 2 could not run (never treat 2 as clean).

import { execFileSync } from 'node:child_process';
import { readFileSync, statSync } from 'node:fs';
import { relative, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const argv = process.argv.slice(2);
const opt = { base: null, bar: 'QUALITY-BAR.md', ignore: [] };
for (let i = 0; i < argv.length; i++) {
  const value = argv[i + 1];
  if (argv[i] === '--base' && value) { opt.base = value; i++; }
  else if (argv[i] === '--bar' && value) { opt.bar = value; i++; }
  else if (argv[i] === '--ignore' && value) { opt.ignore.push(value); i++; }
  else stop(`unknown or incomplete argument: ${argv[i]}`);
}

function stop(message) {
  console.error(`floor-guard: ${message}`);
  process.exit(2);
}

function git(...args) {
  try {
    return execFileSync('git', args, { encoding: 'utf8', maxBuffer: 256 * 1024 * 1024, stdio: ['ignore', 'pipe', 'ignore'] });
  } catch {
    return null;
  }
}

const top = git('rev-parse', '--show-toplevel')?.trim();
if (!top) stop('not inside a git work tree');
process.chdir(top);

const candidates = opt.base ? [opt.base] : ['origin/main', 'origin/master', 'main', 'master'];
let mergeBase = null;
for (const ref of candidates) {
  mergeBase = git('merge-base', ref, 'HEAD')?.trim() || null;
  if (mergeBase) break;
}
if (!mergeBase) stop(`no merge base found (tried ${candidates.join(', ')}); pass --base <ref>`);

const self = relative(top, resolve(fileURLToPath(import.meta.url))).split('\\').join('/');
const skipped = (file) => file === self || opt.ignore.some((prefix) => file.startsWith(prefix));

// Collect added and removed lines per file.
const added = [];
const removed = [];
const deletedFiles = [];

const diff = git('diff', '--unified=0', '--no-color', '--no-ext-diff', mergeBase, '--');
if (diff === null) stop(`could not diff against ${mergeBase}`);

let file = '';
let oldFile = '';
let inHeader = false;
const strip = (name) => name.replace(/^"?[ab]\//, '').replace(/"$/, '');
for (const line of diff.split('\n')) {
  if (line.startsWith('diff --git ')) { inHeader = true; continue; }
  if (line.startsWith('@@')) { inHeader = false; continue; }
  if (inHeader) {
    // Header lines only count before the first hunk; inside a hunk "+++x" is content.
    if (line.startsWith('--- ')) oldFile = strip(line.slice(4));
    if (line.startsWith('+++ ')) {
      const newFile = strip(line.slice(4));
      file = newFile === '/dev/null' ? oldFile : newFile;
      if (newFile === '/dev/null') deletedFiles.push(file);
    }
    continue;
  }
  if (line.startsWith('+')) added.push({ file, text: line.slice(1) });
  else if (line.startsWith('-')) removed.push({ file, text: line.slice(1) });
}

// git diff does not show untracked files, so read them directly as all-added.
const untracked = git('ls-files', '--others', '--exclude-standard', '-z');
if (untracked === null) stop('could not list untracked files');
for (const name of untracked.split('\0').filter(Boolean)) {
  try {
    if (statSync(name).size > 1024 * 1024) continue;
    const body = readFileSync(name, 'utf8');
    if (body.includes('\0')) continue;
    for (const text of body.split('\n')) added.push({ file: name, text });
  } catch {
    stop(`could not read untracked file ${name}`);
  }
}

// Patterns. Extend these for your stack; keep the rest as is.
const SUPPRESSION = /@ts-ignore|@ts-nocheck|@ts-expect-error|eslint-disable|biome-ignore|prettier-ignore|#\s*noqa|#\s*type:\s*ignore|istanbul ignore|c8 ignore|v8 ignore|nosemgrep|gitleaks:allow|Stryker disable|@SuppressWarnings|#\s*nosec|\/\/\s*nolint/;
const SKIP = /\b(?:describe|it|test)\.(?:skip|todo|only)\b|\bx(?:it|describe|test)\s*\(|@pytest\.mark\.(?:skip|xfail)|@unittest\.skip|\bt\.Skip\(|@Disabled\b|@Ignore\b/;
const STUB = /not[ _]?implemented|NotImplementedError|catch\s*(?:\([^)]*\))?\s*\{\s*\}|except[^:\n]*:\s*pass\b|\b(?:TODO|FIXME)\b|unimplemented!\(|todo!\(/i;
const ASSERTION = /\b(?:expect|assert\w*|should)\b\s*[.(]|\bt\.(?:Error|Fatal)f?\(/;

const isProse = (name) => /\.(?:md|mdx|txt|rst)$/i.test(name);
const isTest = (name) => /(?:^|\/)(?:tests?|__tests__|e2e|spec)\//.test(name) || /\.(?:test|spec)\.[cm]?[jt]sx?$/.test(name) || /(?:^|\/)test_[^/]+\.py$/.test(name) || /_test\.(?:go|py)$/.test(name);
const isBar = (name) => name === opt.bar || name.endsWith(`/${opt.bar}`);
const isRuleLine = (text) => /^\s*(?:[-*]\s+\S|\|\s*[^|\s-])/.test(text);

const findings = [];
const report = (rule, name, text) => findings.push({ rule, name, text: text.trim().slice(0, 110) });

for (const { file: name, text } of added) {
  if (skipped(name)) continue;
  if (isBar(name)) {
    if (/^\s*\|\s*X\d+\s*\|/.test(text)) report('exception-added', name, text);
    continue;
  }
  if (isProse(name)) continue;
  // Print the marker only: a line carrying an allow-comment may also carry a secret.
  const marker = text.match(SUPPRESSION);
  if (marker) report('checker-silenced', name, marker[0]);
  if (isTest(name) && SKIP.test(text)) report('test-skipped', name, text);
  if (STUB.test(text)) report('unfinished-work', name, text);
}

for (const name of deletedFiles) {
  if (!skipped(name) && isTest(name)) report('test-deleted', name, 'file deleted');
}

// A test file that survives with fewer assertion lines than it lost was made easier.
const balance = new Map();
const bump = (name, by) => balance.set(name, (balance.get(name) ?? 0) + by);
for (const { file: name, text } of removed) if (isTest(name) && ASSERTION.test(text)) bump(name, -1);
for (const { file: name, text } of added) if (isTest(name) && ASSERTION.test(text)) bump(name, 1);
for (const [name, net] of balance) {
  if (net < 0 && !deletedFiles.includes(name) && !skipped(name)) {
    report('assertions-removed', name, `${-net} more assertion line(s) removed than added`);
  }
}

// Any removed or rewritten rule line in the bar file needs a human decision. The guard
// does not try to tell tightening from loosening; a person reads the two lines.
for (const { file: name, text } of removed) {
  if (isBar(name) && isRuleLine(text)) report('bar-edited', name, text);
}
if (deletedFiles.some(isBar)) report('bar-deleted', opt.bar, 'quality bar file deleted');

if (findings.length === 0) {
  console.log(`floor-guard: clean (base ${mergeBase.slice(0, 10)}, ${added.length} added and ${removed.length} removed lines checked)`);
  process.exit(0);
}

console.error(`floor-guard: ${findings.length} finding(s) against base ${mergeBase.slice(0, 10)}`);
for (const f of findings) console.error(`  [${f.rule}] ${f.name}: ${f.text}`);
console.error('\nEach line is a way the bar may have been lowered. Fix the code, or record an exception with an owner and an expiry in the quality bar file and tell the user.');
process.exit(1);
