#!/usr/bin/env node
// Size report and budget check for a build output folder. Node standard library only, read-only
// (it writes one file, and only when --save is given).
//
//   node bundle-report.mjs <dir> [--top 15] [--entry index.html] [--json]
//                                [--save report.json] [--baseline report.json]
//                                [--budget initial-js.gzip=200kB] [--budgets budgets.json]
//                                [--max-growth 5%] [--exact-limit 4MB] [--sample-over 64MB]
//
// Exit 0: report printed, every budget met. Exit 1: a budget or --max-growth was exceeded.
// Exit 2: bad usage. Sizes use kB = 1000 bytes, as bundlers print them.
//
// It reads files on disk. It does not load the page, so it cannot tell which files a visit really
// downloads, what the server sends as Content-Encoding, or what the code costs to parse and run.

import { readdirSync, lstatSync, openSync, readSync, closeSync, readFileSync, writeFileSync, existsSync, createReadStream } from 'node:fs';
import { join, relative, resolve, extname, basename, dirname, sep, posix } from 'node:path';
import { gzipSync, brotliCompressSync, createGzip, createBrotliCompress, constants as Z } from 'node:zlib';

const TYPES = {
  js: ['.js', '.mjs', '.cjs'],
  css: ['.css'],
  html: ['.html', '.htm'],
  wasm: ['.wasm'],
  image: ['.png', '.jpg', '.jpeg', '.gif', '.webp', '.avif', '.svg', '.ico', '.bmp', '.ktx2', '.ktx', '.basis', '.dds', '.hdr', '.exr'],
  font: ['.woff2', '.woff', '.ttf', '.otf', '.eot'],
  model: ['.glb', '.gltf', '.obj', '.fbx', '.usdz', '.drc', '.ply', '.stl', '.splat'],
  media: ['.mp4', '.webm', '.mov', '.mp3', '.ogg', '.wav', '.m4a', '.aac', '.flac'],
  data: ['.json', '.bin', '.csv', '.tsv', '.txt', '.xml', '.geojson', '.pbf', '.mvt', '.dat', '.db', '.sqlite', '.arrow', '.parquet', '.webmanifest', '.md', '.yaml', '.yml'],
  map: ['.map'],
};
const TYPE_OF = new Map(Object.entries(TYPES).flatMap(([type, exts]) => exts.map((e) => [e, type])));
const TYPE_ORDER = ['js', 'css', 'html', 'wasm', 'font', 'image', 'model', 'media', 'data', 'other', 'map'];
// Compressed at the best setting (gzip 9, brotli 11) when under --exact-limit.
const TEXT = new Set(['.js', '.mjs', '.cjs', '.css', '.html', '.htm', '.wasm', '.svg', '.json', '.geojson', '.csv', '.tsv', '.txt', '.xml', '.webmanifest', '.md', '.yaml', '.yml', '.map', '.gltf', '.obj', '.ttf', '.otf', '.eot', '.ico', '.bmp']);
// Already compressed inside the format: transfer compression buys almost nothing, so it is not tried.
const STORED = new Set(['.png', '.jpg', '.jpeg', '.gif', '.webp', '.avif', '.woff2', '.woff', '.mp4', '.webm', '.mov', '.mp3', '.ogg', '.m4a', '.aac', '.flac', '.drc', '.usdz', '.parquet', '.gz', '.br', '.zip', '.zst']);
const SAMPLE = 256 * 1024;

function fail(message) { console.error(`bundle-report: ${message}`); process.exit(2); }

function parseSize(text) {
  const m = /^\s*([\d.]+)\s*(b|kb|mb|gb|kib|mib|gib)?\s*$/i.exec(String(text));
  if (!m) fail(`cannot read size "${text}" (examples: 200kB, 1.5MB, 150000)`);
  const unit = (m[2] || 'b').toLowerCase();
  const mult = { b: 1, kb: 1e3, mb: 1e6, gb: 1e9, kib: 1024, mib: 1024 ** 2, gib: 1024 ** 3 }[unit];
  return Math.round(parseFloat(m[1]) * mult);
}

function fmt(bytes) {
  if (bytes == null) return '-';
  const abs = Math.abs(bytes);
  if (abs >= 1e9) return `${(bytes / 1e9).toFixed(2)} GB`;
  if (abs >= 1e6) return `${(bytes / 1e6).toFixed(2)} MB`;
  if (abs >= 1e3) return `${(bytes / 1e3).toFixed(1)} kB`;
  return `${bytes} B`;
}
const signed = (bytes) => (bytes > 0 ? '+' : '') + fmt(bytes);
const pct = (now, was) => (was ? `${now >= was ? '+' : ''}${(((now - was) / was) * 100).toFixed(1)}%` : 'new');

// ---- arguments ----
const argv = process.argv.slice(2);
const opt = { top: 15, entries: [], json: false, save: null, baseline: null, budgets: {}, maxGrowth: null, exactLimit: 4e6, sampleOver: 64e6 };
let dirArg = null;
for (let i = 0; i < argv.length; i++) {
  const a = argv[i];
  const next = () => (i + 1 < argv.length ? argv[++i] : fail(`${a} needs a value`));
  if (a === '--top') opt.top = Math.max(0, parseInt(next(), 10) || 0);
  else if (a === '--entry') opt.entries.push(next());
  else if (a === '--json') opt.json = true;
  else if (a === '--save') opt.save = next();
  else if (a === '--baseline') opt.baseline = next();
  else if (a === '--exact-limit') opt.exactLimit = parseSize(next());
  else if (a === '--sample-over') opt.sampleOver = parseSize(next());
  else if (a === '--max-growth') opt.maxGrowth = parseFloat(next());
  else if (a === '--budget') {
    const [key, value] = next().split('=');
    if (!key || value === undefined) fail('--budget takes key=size, for example --budget initial-js.gzip=200kB');
    opt.budgets[key] = parseSize(value);
  } else if (a === '--budgets') {
    const file = next();
    let parsed;
    try { parsed = JSON.parse(readFileSync(file, 'utf8')); } catch (e) { fail(`cannot read budgets file ${file}: ${e.message}`); }
    for (const [key, value] of Object.entries(parsed)) opt.budgets[key] = parseSize(value);
  } else if (a === '--help' || a === '-h') {
    console.log(readFileSync(new URL(import.meta.url), 'utf8').split('\n').slice(1, 15).map((l) => l.replace(/^\/\/ ?/, '')).join('\n'));
    process.exit(0);
  } else if (a.startsWith('--')) fail(`unknown option ${a}`);
  else if (dirArg === null) dirArg = a;
  else fail(`unexpected argument ${a}`);
}
if (!dirArg) fail('usage: node bundle-report.mjs <dir> [options]   (--help lists them)');
const root = resolve(dirArg);
if (!existsSync(root) || !lstatSync(root).isDirectory()) fail(`${dirArg} is not a directory`);
if (opt.maxGrowth !== null && (Number.isNaN(opt.maxGrowth) || !opt.baseline)) fail('--max-growth needs a percentage and a --baseline');

// ---- walk ----
function walk(dir, out) {
  for (const name of readdirSync(dir).sort()) {
    const full = join(dir, name);
    const st = lstatSync(full);
    if (st.isSymbolicLink()) continue;
    if (st.isDirectory()) { if (name !== 'node_modules' && name !== '.git') walk(full, out); continue; }
    if (st.isFile()) out.push({ full, size: st.size });
  }
  return out;
}

function readWindow(fd, start, length) {
  const buf = Buffer.alloc(length);
  const n = readSync(fd, buf, 0, length, start);
  return n === length ? buf : buf.subarray(0, n);
}

const gz = (buf, level) => gzipSync(buf, { level }).length;
const brParams = (quality, size) => ({ params: { [Z.BROTLI_PARAM_QUALITY]: quality, [Z.BROTLI_PARAM_SIZE_HINT]: size } });
const br = (buf, quality) => brotliCompressSync(buf, brParams(quality, buf.length)).length;

// The whole file through gzip and brotli at once, as streams, so memory stays flat for large files.
function streamSizes(file, level, quality) {
  const count = (stream) => new Promise((done, bad) => { let n = 0; stream.on('data', (c) => { n += c.length; }).on('end', () => done(n)).on('error', bad); });
  const src = createReadStream(file.full, { highWaterMark: 1 << 20 });
  const g = createGzip({ level }), b = createBrotliCompress(brParams(quality, file.size));
  src.on('error', (e) => { g.destroy(e); b.destroy(e); });
  src.pipe(g); src.pipe(b);
  return Promise.all([count(g), count(b)]);
}

// how: 'best'    whole file at gzip 9 and brotli 11 (text formats under --exact-limit)
//      'fast'    whole file at gzip 6 and brotli 5 (binary formats, and text over the limit)
//      'sampled' 16 windows of 256 kB scaled up (files over --sample-over); a rough figure
//      'stored'  the format is already compressed, so nothing was tried
async function compressedSizes(file, ext) {
  if (file.size === 0) return { gzip: 0, brotli: 0, how: 'best' };
  if (STORED.has(ext)) return { gzip: file.size, brotli: file.size, how: 'stored' };
  if (TEXT.has(ext) && file.size <= opt.exactLimit) {
    const [gzip, brotli] = await streamSizes(file, 9, 11);
    return { gzip, brotli, how: 'best' };
  }
  if (file.size <= opt.sampleOver) {
    const [gzip, brotli] = await streamSizes(file, 6, 5);
    // Compressed output can come out larger than the input; a server would then send the file as it is.
    return { gzip: Math.min(file.size, gzip), brotli: Math.min(file.size, brotli), how: 'fast' };
  }
  const fd = openSync(file.full, 'r');
  try {
    let raw = 0, g = 0, b = 0;
    const windows = 16, step = (file.size - SAMPLE) / (windows - 1);
    for (let i = 0; i < windows; i++) {
      const buf = readWindow(fd, Math.floor(i * step), SAMPLE);
      raw += buf.length; g += gz(buf, 6); b += br(buf, 5);
    }
    return { gzip: Math.min(file.size, Math.round((file.size * g) / raw)), brotli: Math.min(file.size, Math.round((file.size * b) / raw)), how: 'sampled' };
  } finally { closeSync(fd); }
}

// Pixel size from the file header, for the formats where it takes a few bytes to find.
function imageSize(file, ext) {
  if (!['.png', '.jpg', '.jpeg', '.gif', '.webp', '.avif', '.ktx2'].includes(ext) || file.size < 30) return null;
  const fd = openSync(file.full, 'r');
  try {
    const head = readWindow(fd, 0, Math.min(file.size, 64 * 1024));
    if (ext === '.png' && head.toString('latin1', 12, 16) === 'IHDR') return [head.readUInt32BE(16), head.readUInt32BE(20)];
    if (ext === '.gif' && head.toString('latin1', 0, 3) === 'GIF') return [head.readUInt16LE(6), head.readUInt16LE(8)];
    if (ext === '.ktx2' && head.toString('latin1', 1, 7) === 'KTX 20') return [head.readUInt32LE(20), head.readUInt32LE(24)];
    if (ext === '.webp' && head.toString('latin1', 8, 12) === 'WEBP') {
      const kind = head.toString('latin1', 12, 16);
      if (kind === 'VP8X') return [1 + head.readUIntLE(24, 3), 1 + head.readUIntLE(27, 3)];
      if (kind === 'VP8 ') return [head.readUInt16LE(26) & 0x3fff, head.readUInt16LE(28) & 0x3fff];
      if (kind === 'VP8L') { const b = head.readUInt32LE(21); return [1 + (b & 0x3fff), 1 + ((b >> 14) & 0x3fff)]; }
    }
    if (ext === '.avif') {
      const at = head.indexOf('ispe', 0, 'latin1');
      if (at > 0 && at + 16 <= head.length) return [head.readUInt32BE(at + 8), head.readUInt32BE(at + 12)];
    }
    if (ext === '.jpg' || ext === '.jpeg') {
      let pos = 2, buf = head, base = 0;
      for (let guard = 0; guard < 400; guard++) {
        if (pos + 9 > buf.length) { // the marker runs past what was read (large EXIF or ICC block): read on from there
          base += pos; if (base + 9 > file.size) return null;
          buf = readWindow(fd, base, Math.min(file.size - base, 64 * 1024)); pos = 0;
        }
        if (buf[pos] !== 0xff) return null;
        const marker = buf[pos + 1];
        if (marker === 0xff) { pos++; continue; }
        if (marker >= 0xc0 && marker <= 0xcf && marker !== 0xc4 && marker !== 0xc8 && marker !== 0xcc) return [buf.readUInt16BE(pos + 7), buf.readUInt16BE(pos + 5)];
        pos += 2 + buf.readUInt16BE(pos + 2);
      }
    }
  } catch { /* unreadable header: report no size */ } finally { closeSync(fd); }
  return null;
}

// A content hash before the extension changes on every build. Replace it so that two builds can be compared.
function stableName(rel) {
  const base = basename(rel);
  const m = /^(.+)[-.]([A-Za-z0-9_-]{8}|[a-f0-9]{8,32})(\.[A-Za-z0-9]+(?:\.map)?)$/.exec(base);
  if (!m || /^[a-z]+$/.test(m[2])) return rel; // eight lowercase letters are a word, not a hash
  const dir = dirname(rel);
  return (dir === '.' ? '' : dir + '/') + `${m[1]}-*${m[3]}`;
}

const files = walk(root, []);
if (files.length === 0) fail(`${dirArg} contains no files`);
process.stderr.write(`bundle-report: ${files.length} files, measuring...\n`);

async function measure(file) {
  const rel = relative(root, file.full).split(sep).join('/');
  const ext = extname(rel).toLowerCase();
  const type = TYPE_OF.get(ext) || 'other';
  const row = { path: rel, key: stableName(rel), type, raw: file.size, ...(await compressedSizes(file, ext)) };
  const px = type === 'image' ? imageSize(file, ext) : null;
  if (px && px[0] > 0 && px[1] > 0) { row.width = px[0]; row.height = px[1]; }
  return row;
}
// Four files at a time: zlib streams run on the thread pool, so this uses the cores without holding many files open.
const rows = new Array(files.length);
let cursor = 0;
await Promise.all(Array.from({ length: Math.min(4, files.length) }, async () => {
  while (cursor < files.length) { const i = cursor++; rows[i] = await measure(files[i]); }
}));
const byPath = new Map(rows.map((r) => [r.path, r]));

// ---- initial load: what the entry HTML asks for, plus the static imports of those modules ----
function findInitial() {
  const entries = (opt.entries.length ? opt.entries : rows.filter((r) => r.type === 'html' && !r.path.includes('/')).map((r) => r.path))
    .filter((p) => byPath.has(p) || (console.error(`bundle-report: entry ${p} not found in ${dirArg}`), false));
  if (entries.length === 0) return null;
  const result = {};
  for (const entry of entries) {
    const seen = new Set([entry]);
    const queue = [];
    const add = (fromPath, spec) => {
      if (!spec || /^([a-z][a-z0-9+.-]*:|\/\/|#)/i.test(spec)) return; // other origins, data: and blob: URLs
      const clean = spec.split(/[?#]/)[0];
      const target = clean.startsWith('/') ? clean.slice(1) : posix.normalize(posix.join(posix.dirname(fromPath), clean));
      if (byPath.has(target) && !seen.has(target)) { seen.add(target); queue.push(target); }
    };
    const html = readFileSync(join(root, entry), 'utf8');
    for (const tag of html.match(/<(script|link)\b[^>]*>/gi) || []) {
      const attr = (name) => (new RegExp(`\\b${name}\\s*=\\s*(?:"([^"]*)"|'([^']*)'|([^\\s>]+))`, 'i').exec(tag) || []).slice(1).find((v) => v !== undefined);
      if (/^<script/i.test(tag)) add(entry, attr('src'));
      else if (/\b(stylesheet|modulepreload|preload)\b/i.test(attr('rel') || '')) add(entry, attr('href'));
    }
    while (queue.length) {
      const path = queue.shift();
      const row = byPath.get(path);
      if (row.type === 'css' && row.raw <= 16e6) {
        for (const m of readFileSync(join(root, path), 'utf8').matchAll(/@import\s+(?:url\()?\s*["']?([^"')\s;]+)/g)) add(path, m[1]);
      }
      if (row.type !== 'js' || row.raw > 16e6) continue;
      const code = readFileSync(join(root, path), 'utf8');
      // Static imports only: `import x from"./a.js"`, `import"./a.js"`, `export*from"./a.js"`. A dynamic import( is skipped.
      for (const m of code.matchAll(/(?:^|[;}\n])\s*(?:import|export)\b(?!\s*\()\s*(?:[\w$*{}\s,]+?\bfrom\s*)?["']([^"'\n]+)["']/g)) add(path, m[1]);
    }
    seen.delete(entry);
    const list = [byPath.get(entry), ...[...seen].map((p) => byPath.get(p))];
    result[entry] = { files: list.map((r) => r.path), ...sum(list), js: sum(list.filter((r) => r.type === 'js')), css: sum(list.filter((r) => r.type === 'css')) };
  }
  return result;
}

function sum(list) {
  return { count: list.length, raw: list.reduce((a, r) => a + r.raw, 0), gzip: list.reduce((a, r) => a + r.gzip, 0), brotli: list.reduce((a, r) => a + r.brotli, 0) };
}

const types = {};
for (const type of TYPE_ORDER) {
  const list = rows.filter((r) => r.type === type);
  if (list.length) types[type] = { ...sum(list), largest: list.reduce((a, r) => (r.raw > a.raw ? r : a)).path };
}
const shipped = rows.filter((r) => r.type !== 'map'); // source maps are not downloaded by visitors
const initial = findInitial();
const firstEntry = initial ? Object.keys(initial)[0] : null;

const groups = {}; // files grouped by name without hash, for comparison between builds
for (const r of shipped) {
  const g = (groups[r.key] ||= { count: 0, raw: 0, gzip: 0, brotli: 0 });
  g.count++; g.raw += r.raw; g.gzip += r.gzip; g.brotli += r.brotli;
}

const report = {
  dir: root,
  generated: new Date().toISOString(),
  units: 'bytes',
  total: sum(shipped),
  types,
  initial,
  files: rows,
  groups,
};

// ---- budgets ----
// Keys: total.<m>  <type>.<m>  largest-<type>.<m>  initial.<m>  initial-js.<m>  initial-css.<m>
// where <m> is raw, gzip or brotli. initial* refer to the first entry HTML (or the first --entry).
function metric(rep, key) {
  const dot = key.lastIndexOf('.');
  const name = key.slice(0, dot), m = key.slice(dot + 1);
  if (dot < 0 || !['raw', 'gzip', 'brotli'].includes(m)) fail(`budget key "${key}" must end in .raw, .gzip or .brotli`);
  const first = rep.initial ? Object.values(rep.initial)[0] : null;
  if (name === 'total') return rep.total[m];
  if (name === 'initial') return first ? first[m] : null;
  if (name === 'initial-js') return first ? first.js[m] : null;
  if (name === 'initial-css') return first ? first.css[m] : null;
  if (name.startsWith('largest-')) {
    const list = rep.files.filter((r) => r.type === name.slice(8));
    return list.length ? Math.max(...list.map((r) => r[m])) : 0;
  }
  if (TYPE_ORDER.includes(name)) return rep.types[name] ? rep.types[name][m] : 0;
  fail(`unknown budget key "${key}" (total, initial, initial-js, initial-css, largest-<type> or one of: ${TYPE_ORDER.join(', ')})`);
}

const failures = [];
const checks = [];
for (const [key, limit] of Object.entries(opt.budgets)) {
  const value = metric(report, key);
  if (value === null) { failures.push(`${key}: no entry HTML found, so the initial load cannot be measured (pass --entry)`); continue; }
  const ok = value <= limit;
  checks.push({ key, value, limit, ok });
  if (!ok) failures.push(`${key} is ${fmt(value)}, over the budget of ${fmt(limit)} by ${fmt(value - limit)}`);
}

// ---- baseline ----
let diff = null;
if (opt.baseline) {
  let base;
  try { base = JSON.parse(readFileSync(opt.baseline, 'utf8')); } catch (e) { fail(`cannot read baseline ${opt.baseline}: ${e.message}`); }
  if (!base.total || !base.groups) fail(`${opt.baseline} is not a report written by --save`);
  const line = (name, now, was) => ({ name, now, was });
  const totals = [line('total', report.total, base.total)];
  const baseFirst = base.initial ? Object.values(base.initial)[0] : null;
  if (firstEntry && baseFirst) {
    totals.push(line('initial', initial[firstEntry], baseFirst), line('initial-js', initial[firstEntry].js, baseFirst.js), line('initial-css', initial[firstEntry].css, baseFirst.css));
  }
  for (const type of TYPE_ORDER) {
    if (type === 'map') continue;
    const zero = { count: 0, raw: 0, gzip: 0, brotli: 0 };
    if (report.types[type] || base.types[type]) totals.push(line(type, report.types[type] || zero, base.types[type] || zero));
  }
  const changed = [];
  for (const key of new Set([...Object.keys(groups), ...Object.keys(base.groups)])) {
    const now = groups[key], was = base.groups[key];
    const d = (now ? now.gzip : 0) - (was ? was.gzip : 0), dr = (now ? now.raw : 0) - (was ? was.raw : 0);
    if (d !== 0 || dr !== 0) changed.push({ key, status: !was ? 'added' : !now ? 'removed' : 'changed', raw: dr, gzip: d, now: now || null, was: was || null });
  }
  changed.sort((a, b) => Math.abs(b.gzip) - Math.abs(a.gzip) || Math.abs(b.raw) - Math.abs(a.raw));
  diff = { baseline: resolve(opt.baseline), baselineGenerated: base.generated, totals, changed };
  if (opt.maxGrowth !== null) {
    for (const t of totals) {
      if (!t.was.gzip) continue;
      const growth = ((t.now.gzip - t.was.gzip) / t.was.gzip) * 100;
      if (growth > opt.maxGrowth) failures.push(`${t.name}.gzip grew ${growth.toFixed(1)}% (${fmt(t.was.gzip)} to ${fmt(t.now.gzip)}), over --max-growth ${opt.maxGrowth}%`);
    }
  }
}

if (opt.save) writeFileSync(opt.save, JSON.stringify(report));

// ---- output ----
if (opt.json) {
  console.log(JSON.stringify({ ...report, budgets: checks, diff, failures }, null, 2));
} else {
  const table = (head, body, rightFrom = 1) => {
    const all = [head, ...body];
    const width = head.map((_, c) => Math.max(...all.map((r) => String(r[c]).length)));
    for (const r of all) console.log(('  ' + r.map((cell, c) => (c >= rightFrom ? String(cell).padStart(width[c]) : String(cell).padEnd(width[c]))).join('  ')).trimEnd());
  };
  const mark = (r) => ({ fast: '~', sampled: '?', stored: '=' }[r.how] || ' ');
  console.log(`Build output: ${root}`);
  console.log(`${shipped.length} files, ${fmt(report.total.raw)} raw` + (types.map ? ` (plus ${fmt(types.map.raw)} of source maps, not counted)` : ''));
  console.log('\nBy type');
  table(['type', 'files', 'raw', 'gzip', 'brotli', 'largest file'],
    Object.entries(types).filter(([t]) => t !== 'map').map(([t, v]) => [t, v.count, fmt(v.raw), fmt(v.gzip), fmt(v.brotli), v.largest]).concat([['total', report.total.count, fmt(report.total.raw), fmt(report.total.gzip), fmt(report.total.brotli), '']]));
  if (initial) {
    for (const [entry, v] of Object.entries(initial)) {
      if (v.count === 1) { console.log(`\nInitial load of ${entry}: the page alone, ${fmt(v.raw)} raw, ${fmt(v.gzip)} gzip (it references no local script or stylesheet)`); continue; }
      console.log(`\nInitial load of ${entry}: the files it references and their static imports`);
      table(['', 'files', 'raw', 'gzip', 'brotli'], [['all', v.count, fmt(v.raw), fmt(v.gzip), fmt(v.brotli)], ['js', v.js.count, fmt(v.js.raw), fmt(v.js.gzip), fmt(v.js.brotli)], ['css', v.css.count, fmt(v.css.raw), fmt(v.css.gzip), fmt(v.css.brotli)]]);
      const list = v.files.map((p) => byPath.get(p)).sort((a, b) => b.raw - a.raw);
      table(['file', 'raw', 'gzip', 'brotli'], list.slice(0, opt.top || 15).map((r) => [r.path, fmt(r.raw), fmt(r.gzip) + mark(r), fmt(r.brotli) + mark(r)]));
      if (list.length > (opt.top || 15)) console.log(`  ... and ${list.length - (opt.top || 15)} smaller files`);
    }
  } else console.log('\nInitial load: no HTML file at the top of the folder (pass --entry path/to/page.html)');
  if (opt.top > 0) {
    console.log(`\nLargest ${Math.min(opt.top, shipped.length)} files`);
    table(['file', 'type', 'raw', 'gzip', 'brotli'], [...shipped].sort((a, b) => b.raw - a.raw).slice(0, opt.top).map((r) => [r.path, r.type, fmt(r.raw), fmt(r.gzip) + mark(r), fmt(r.brotli) + mark(r)]), 2);
    const images = shipped.filter((r) => r.width).map((r) => ({ ...r, decoded: r.width * r.height * 4 })).sort((a, b) => b.decoded - a.decoded).slice(0, opt.top);
    if (images.length) {
      console.log(`\nLargest ${images.length} images by pixel count (decoded = width x height x 4 bytes; add a third for mipmaps on a GPU)`);
      table(['file', 'pixels', 'on disk', 'decoded'], images.map((r) => [r.path, `${r.width}x${r.height}`, fmt(r.raw), fmt(r.decoded)]));
    }
    console.log('\n  unmarked: whole file at gzip 9 and brotli 11, what a build-time precompression step reaches');
    console.log('  ~ whole file at gzip 6 and brotli 5, about what a server compressing on the fly produces');
    console.log('  = format is already compressed, counted at its raw size   ? over --sample-over, scaled up from samples, rough');
  }
  if (diff) {
    console.log(`\nAgainst baseline ${opt.baseline} (${diff.baselineGenerated})`);
    table(['', 'raw', 'gzip', 'brotli', 'gzip change'], diff.totals.map((t) => [t.name, signed(t.now.raw - t.was.raw), signed(t.now.gzip - t.was.gzip), signed(t.now.brotli - t.was.brotli), pct(t.now.gzip, t.was.gzip)]));
    if (diff.changed.length === 0) console.log('  no file changed size');
    else {
      console.log(`  ${diff.changed.length} file groups changed (hashes in names ignored); largest ${Math.min(opt.top || 15, diff.changed.length)} by gzip change:`);
      table(['file', 'status', 'raw', 'gzip'], diff.changed.slice(0, opt.top || 15).map((c) => [c.key + ((c.now || c.was).count > 1 ? ` (${(c.now || c.was).count} files)` : ''), c.status, signed(c.raw), signed(c.gzip)]), 2);
    }
  }
  if (checks.length) {
    console.log('\nBudgets');
    table(['key', 'value', 'budget', ''], checks.map((c) => [c.key, fmt(c.value), fmt(c.limit), c.ok ? 'ok' : 'OVER']));
  }
  if (opt.save) console.log(`\nSaved ${opt.save}`);
}
for (const f of failures) console.error(`bundle-report: FAIL ${f}`);
process.exit(failures.length ? 1 : 0);
