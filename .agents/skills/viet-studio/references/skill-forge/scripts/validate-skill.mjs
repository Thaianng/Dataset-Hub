#!/usr/bin/env node
// Structural check for a skill directory. Node standard library only.
//
//   node validate-skill.mjs <skill-dir> [<skill-dir> ...] [--strict] [--json]
//
// Exit 0: no errors. Exit 1: errors (or warnings with --strict). Exit 2: bad usage.
// It checks structure only. Whether the skill triggers and helps is a job for evals.

import { readFileSync, existsSync, readdirSync, statSync } from 'node:fs';
import { join, basename, resolve, relative, sep } from 'node:path';

const SPEC_KEYS = new Set(['name', 'description', 'license', 'compatibility', 'metadata', 'allowed-tools']);
const LIMITS = { nameMax: 64, descHard: 1024, descWarn: 700, descMin: 80, bodyHard: 500, bodyWarn: 300, bodyMin: 20, refToc: 300 };
const BUNDLE_DIRS = ['references', 'assets', 'scripts'];

// Minimal frontmatter reader: top-level "key: value", quoted values, block scalars (| and >),
// indented continuation lines, and nested maps (kept as raw text). Enough for skill metadata.
function parseFrontmatter(text) {
  const lines = text.split('\n');
  const out = {};
  const raw = {};
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    const m = /^([A-Za-z0-9_-]+):(.*)$/.exec(line);
    if (!m) { i++; continue; }
    const key = m[1];
    let value = m[2].trim();
    const block = [];
    i++;
    while (i < lines.length && (/^\s+\S/.test(lines[i]) || lines[i].trim() === '')) { block.push(lines[i]); i++; }
    const joined = block.map((l) => l.trim()).filter(Boolean);
    let style = 'plain';
    if (/^[|>][+-]?\d*$/.test(value)) {
      style = 'block';
      value = value[0] === '|' ? block.map((l) => l.trim()).join('\n').trim() : joined.join(' ');
    } else if (/^".*"$|^'.*'$/.test(value) && joined.length === 0) {
      style = 'quoted';
      value = value.slice(1, -1);
    } else if (joined.length) {
      value = [value, ...joined].filter(Boolean).join(' ');
      if (m[2].trim() === '') style = 'nested';
    }
    out[key] = value;
    raw[key] = style;
  }
  return { data: out, style: raw };
}

function listFiles(dir) {
  const found = [];
  for (const entry of readdirSync(dir)) {
    if (entry.startsWith('.') || entry === 'node_modules' || entry === '__pycache__') continue;
    const full = join(dir, entry);
    if (statSync(full).isDirectory()) found.push(...listFiles(full));
    else found.push(full);
  }
  return found;
}

function validate(dirArg) {
  const dir = resolve(dirArg);
  const errors = [];
  const warnings = [];
  const info = { skill: basename(dir), path: dir };
  const done = () => ({ ...info, errors, warnings });

  const skillPath = join(dir, 'SKILL.md');
  if (!existsSync(dir) || !statSync(dir).isDirectory()) { errors.push('not a directory'); return done(); }
  if (!existsSync(skillPath)) { errors.push('SKILL.md not found (the file name is case sensitive)'); return done(); }

  const text = readFileSync(skillPath, 'utf8').replace(/\r\n/g, '\n');
  const fm = /^---\n([\s\S]*?)\n---[ \t]*(?:\n|$)/.exec(text);
  if (!fm) { errors.push('no frontmatter: SKILL.md must start with a --- line and close the block with another ---'); return done(); }

  const { data, style } = parseFrontmatter(fm[1]);
  const body = text.slice(fm[0].length);
  const bodyLines = body.replace(/\n+$/, '').split('\n').length;
  info.bodyLines = bodyLines;

  for (const key of Object.keys(data)) {
    if (!SPEC_KEYS.has(key)) errors.push(`unknown frontmatter key "${key}" (allowed: ${[...SPEC_KEYS].join(', ')})`);
  }

  // name
  const name = data.name;
  if (!name) errors.push('frontmatter has no "name"');
  else {
    if (!/^[a-z0-9]+(-[a-z0-9]+)*$/.test(name)) errors.push(`name "${name}" must be lowercase letters, digits and single hyphens`);
    if (name.length > LIMITS.nameMax) errors.push(`name is ${name.length} characters (max ${LIMITS.nameMax})`);
    if (name !== basename(dir)) errors.push(`name "${name}" does not match directory "${basename(dir)}"`);
  }

  // description
  const desc = data.description;
  if (!desc) errors.push('frontmatter has no "description"');
  else {
    info.descriptionChars = desc.length;
    if (desc.length > LIMITS.descHard) errors.push(`description is ${desc.length} characters (hard limit ${LIMITS.descHard})`);
    else if (desc.length > LIMITS.descWarn) warnings.push(`description is ${desc.length} characters; it is loaded in every session, aim under ${LIMITS.descWarn}`);
    if (desc.length < LIMITS.descMin) warnings.push(`description is only ${desc.length} characters; say what the skill does and when to use it`);
    if (/[<>]/.test(desc)) errors.push('description contains < or >');
    if (style.description === 'plain' && /: | #/.test(desc)) errors.push('unquoted description contains ": " or " #", which breaks or truncates YAML; quote it or reword');
    // "When" cues in English or Vietnamese: a description written in the user's own language is fine.
    if (!/\b(use|when|whenever)\b|dùng (mỗi )?khi|sử dụng khi|mỗi khi|khi người dùng|khi (nào )?cần/i.test(desc)) warnings.push('description does not say when to use the skill');
    if (/\b(I can|I will|I help|you can|you should)\b/.test(desc)) warnings.push('description is in first or second person; write it in third person');
  }

  // body size and content
  if (bodyLines > LIMITS.bodyHard) errors.push(`body is ${bodyLines} lines (max ${LIMITS.bodyHard}); move depth into references/`);
  else if (bodyLines > LIMITS.bodyWarn) warnings.push(`body is ${bodyLines} lines; aim under ${LIMITS.bodyWarn} and move depth into references/`);
  if (bodyLines < LIMITS.bodyMin) warnings.push(`body is only ${bodyLines} lines; is this a skill or one line for the context file?`);
  if (/\bTODO\b|lorem ipsum|Replace (this|with)/i.test(text)) warnings.push('placeholder text left in SKILL.md (TODO, "Replace this", lorem ipsum)');
  const shouting = (body.match(/\b(MUST|NEVER|ALWAYS)\b/g) || []).length;
  if (shouting >= 5) warnings.push(`${shouting} capitalised MUST/NEVER/ALWAYS; give the reason for a rule instead of raising its volume`);

  // referenced files (fenced code blocks are skipped, so example trees do not count)
  const prose = body.replace(/^(```|~~~)[\s\S]*?^\1[^\n]*$/gm, '');
  if (/(^|[\s`"'(])(\/home\/|\/Users\/|[A-Z]:\\)/.test(prose)) warnings.push('absolute machine path in the body; use paths relative to the skill directory');
  const mentioned = new Set();
  for (const m of prose.matchAll(/(?:^|[^A-Za-z0-9_.\/-])((?:references|assets|scripts)\/[A-Za-z0-9_.\/-]*[A-Za-z0-9_])/g)) mentioned.add(m[1]);
  for (const m of prose.matchAll(/\]\(([^)\s]+)\)/g)) {
    const target = m[1].split('#')[0];
    if (target && !/^[a-z][a-z0-9+.-]*:/i.test(target) && !target.startsWith('/')) mentioned.add(target.replace(/^\.\//, ''));
  }
  for (const ref of mentioned) {
    if (!existsSync(join(dir, ref))) errors.push(`SKILL.md points to "${ref}", which does not exist`);
  }

  // bundled files: orphans, long references without contents
  for (const sub of BUNDLE_DIRS) {
    const subDir = join(dir, sub);
    if (!existsSync(subDir)) continue;
    const files = listFiles(subDir);
    if (files.length === 0) warnings.push(`${sub}/ is empty; remove it`);
    for (const file of files) {
      const rel = relative(dir, file).split(sep).join('/');
      const covered = [...mentioned].some((ref) => rel === ref || rel.startsWith(ref.replace(/\/$/, '') + '/'));
      if (!covered) warnings.push(`${rel} is never mentioned in SKILL.md, so nothing tells the model when to open it`);
      if (sub === 'references' && rel.endsWith('.md')) {
        const refText = readFileSync(file, 'utf8');
        const n = refText.split('\n').length;
        if (n > LIMITS.refToc && !/^#{1,3}\s*(table of )?contents\s*$/im.test(refText)) warnings.push(`${rel} is ${n} lines with no "Contents" section`);
      }
    }
  }
  return done();
}

const args = process.argv.slice(2);
const flags = new Set(args.filter((a) => a.startsWith('--')));
const dirs = args.filter((a) => !a.startsWith('--'));
if (dirs.length === 0 || [...flags].some((f) => !['--strict', '--json'].includes(f))) {
  console.error('usage: node validate-skill.mjs <skill-dir> [<skill-dir> ...] [--strict] [--json]');
  process.exit(2);
}

const results = dirs.map(validate);
if (flags.has('--json')) {
  console.log(JSON.stringify(results, null, 2));
} else {
  for (const r of results) {
    const status = r.errors.length ? 'FAIL' : r.warnings.length ? 'WARN' : 'OK';
    const size = r.bodyLines ? ` (description ${r.descriptionChars ?? 0} chars, body ${r.bodyLines} lines)` : '';
    console.log(`${status}  ${r.skill}${size}`);
    for (const e of r.errors) console.log(`  error: ${e}`);
    for (const w of r.warnings) console.log(`  warn:  ${w}`);
  }
}
const failed = results.some((r) => r.errors.length || (flags.has('--strict') && r.warnings.length));
process.exit(failed ? 1 : 0);
