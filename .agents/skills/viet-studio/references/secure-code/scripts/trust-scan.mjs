#!/usr/bin/env node
// First-pass map of a codebase's trust surface. Node standard library only. Read-only.
//
//   node trust-scan.mjs <dir> [<dir> ...] [--only entry|sinks|secrets] [--skip <text>] [--json]
//
// Prints three lists:
//   1. ENTRY POINTS  where a request, job or message enters (JS and TS only), with the
//                    lines that look like an auth or origin gate, in file order.
//   2. SINKS         lines where input could reach HTML, SQL text, a shell, a file path,
//                    an outbound URL, a redirect, a model call, a cookie, a log (JS and TS only).
//   3. SECRETS       lines that match a credential pattern, in any text file. Prints the
//                    file, line, rule, identifier name and length. The matched value is
//                    never printed, here or in any excerpt of the other two lists.
//
// Files whose name says they hold secrets (.env, .dev.vars, *.pem, *.key and the like)
// are never opened; they are listed by name so you can check that git ignores them.
// --skip <text> also leaves out any file whose path contains <text> (repeatable).
//
// It matches one line at a time with regular expressions. It does not follow data flow,
// does not know whether a value is attacker-controlled, and does not see routes or
// queries built by a framework at run time. Every line is a place to read, not a finding.
//
// Exit 0: listing printed. Exit 2: bad usage or unreadable directory.

import { readFileSync, readdirSync, statSync, existsSync } from 'node:fs';
import { join, resolve, relative, basename, extname, sep } from 'node:path';

const USAGE = 'usage: node trust-scan.mjs <dir> [<dir> ...] [--only entry|sinks|secrets] [--skip <text>] [--json]';
const SKIP_DIRS = new Set([
  'node_modules', '.git', 'dist', 'build', 'out', 'coverage', 'vendor', 'target', '__pycache__',
  '.next', '.nuxt', '.svelte-kit', '.turbo', '.cache', '.venv', 'venv', '.wrangler', '.idea', '.vscode',
]);
const LOCKFILES = new Set(['package-lock.json', 'pnpm-lock.yaml', 'yarn.lock', 'bun.lockb', 'Cargo.lock', 'go.sum', 'poetry.lock', 'uv.lock']);
const CODE_EXT = new Set(['.ts', '.tsx', '.mts', '.cts', '.js', '.jsx', '.mjs', '.cjs', '.vue', '.svelte', '.astro']);
const TEXT_EXT = new Set([
  ...CODE_EXT, '.json', '.jsonc', '.yml', '.yaml', '.toml', '.ini', '.cfg', '.conf', '.xml', '.html', '.md', '.txt',
  '.py', '.go', '.rs', '.java', '.kt', '.rb', '.php', '.cs', '.swift', '.sh', '.bash', '.zsh', '.sql', '.tf', '.properties', '.gradle',
]);
const MAX_BYTES = 1024 * 1024;

// Names that mean "this file is where secrets live". Never opened.
const SECRET_NAME = /^(\.env(\..+)?|\.dev\.vars(\..+)?|\.npmrc|\.netrc|id_(rsa|dsa|ecdsa|ed25519)|.*\.(pem|key|p12|pfx|jks|keystore)|.*(credentials|service[-_]?account|secrets?|token)s?.*\.json)$/i;
const SECRET_NAME_OK = /^\.env\.(example|sample|template|dist)$/i;

function fail(message) {
  console.error(message);
  console.error(USAGE);
  process.exit(2);
}

// ---------- arguments ----------
const argv = process.argv.slice(2);
const dirs = [];
const skips = [];
let only = null;
let asJson = false;
for (let i = 0; i < argv.length; i++) {
  const a = argv[i];
  if (a === '--json') asJson = true;
  else if (a === '--only') { only = argv[++i]; if (!['entry', 'sinks', 'secrets'].includes(only)) fail('--only takes entry, sinks or secrets'); }
  else if (a === '--skip') { const s = argv[++i]; if (!s) fail('--skip needs a value'); skips.push(s); }
  else if (a.startsWith('--')) fail(`unknown option ${a}`);
  else dirs.push(a);
}
if (dirs.length === 0) fail('no directory given');
for (const d of dirs) if (!existsSync(d) || !statSync(d).isDirectory()) fail(`not a directory: ${d}`);

// ---------- secret rules (shared: also used to redact excerpts) ----------
const SECRET_RULES = [
  ['private-key-block', /-----BEGIN [A-Z ]*PRIVATE KEY-----/g],
  ['aws-access-key-id', /\bAKIA[0-9A-Z]{16}\b/g],
  ['github-token', /\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{22,})\b/g],
  ['google-api-key', /\bAIza[0-9A-Za-z_-]{35}\b/g],
  ['slack-token', /\bxox[baprs]-[A-Za-z0-9-]{10,}/g],
  ['stripe-live-key', /\b(?:sk|rk)_live_[A-Za-z0-9]{16,}\b/g],
  ['sk-prefixed-api-key', /\bsk-[A-Za-z0-9_-]{20,}/g],
  ['jwt', /\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}/g],
  ['credentials-in-url', /\b[a-z][a-z0-9+.-]*:\/\/[^\/\s:@'"`]+:[^\/\s:@'"`${}<>]{3,}@/gi],
];
const ASSIGN = /([A-Za-z0-9_.-]*(?:passw(?:or)?d|secret|token|api[_-]?key|private[_-]?key|access[_-]?key|auth)[A-Za-z0-9_-]*)["']?\s*[:=]\s*(["'`])([^"'`\s]{12,})\2/gi;
const PLACEHOLDER = /example|sample|change[-_ ]?me|your[-_ ]|placeholder|dummy|xxxx|\*\*\*|<|\$\{|process\.env|import\.meta|^[a-z]+([-_ ][a-z]+)*$/i;

function entropy(s) {
  const freq = new Map();
  for (const ch of s) freq.set(ch, (freq.get(ch) || 0) + 1);
  let h = 0;
  for (const n of freq.values()) { const p = n / s.length; h -= p * Math.log2(p); }
  return h;
}
const looksRandom = (v) => !PLACEHOLDER.test(v) && /[A-Za-z]/.test(v) && /\d/.test(v) && entropy(v) >= 3.5;

function secretHits(line) {
  const hits = [];
  for (const [rule, re] of SECRET_RULES) {
    re.lastIndex = 0;
    for (const m of line.matchAll(re)) hits.push({ rule, name: '', start: m.index, end: m.index + m[0].length, length: m[0].length });
  }
  ASSIGN.lastIndex = 0;
  for (const m of line.matchAll(ASSIGN)) {
    const value = m[3];
    if (!looksRandom(value)) continue;
    const start = m.index + m[0].lastIndexOf(value);
    if (hits.some((h) => start >= h.start && start < h.end)) continue; // already covered by a named rule
    hits.push({ rule: 'assigned-literal', name: m[1], start, end: start + value.length, length: value.length });
  }
  return hits;
}

// An excerpt of a source line that is safe to print: secret matches replaced, length capped.
function excerpt(line) {
  let out = line;
  for (const h of secretHits(line).sort((a, b) => b.start - a.start)) out = out.slice(0, h.start) + '[redacted]' + out.slice(h.end);
  out = out.trim().replace(/\s+/g, ' ');
  return out.length > 120 ? out.slice(0, 117) + '...' : out;
}

// ---------- entry-point rules ----------
const METHODS = 'get|post|put|patch|delete|head|options|all|use';
const ROUTE_CALL = new RegExp(`\\b[A-Za-z_$][\\w$]*\\.(${METHODS})\\(\\s*(['"\`])(\\/[^'"\`]*)\\2`, 'i');
const PATH_COMPARE = /\b(?:path(?:name)?|url\.pathname|pathname)\s*===?\s*(['"`])(\/[^'"`]*)\1/;
const PATH_PREFIX = /\b(?:path(?:name)?|url\.pathname)\.startsWith\(\s*(['"`])(\/[^'"`]*)\1/;
const METHOD_COMPARE = /\bmethod\s*===?\s*['"`](GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)['"`]/g;
const REGEX_ROUTE = /(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*[^;]*\.match\(\s*\/(\^?\\\/(?:\\\/|[^\/])*)\/[a-z]*\s*\)/;
const HANDLER_EXPORT = /^\s*export\s+(?:async\s+)?(?:function|const)\s+(GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)\b/;
const RUNTIME_HANDLER = /^\s*(?:async\s+)?(fetch|scheduled|queue|email|tail)\s*\([^)]*\)\s*(?::[^{]+)?\{/;
const EVENT_HANDLER = /\baddEventListener\(\s*['"](fetch|message|push|notificationclick|sync)['"]/;
const SERVER_ACTION = /^\s*['"]use server['"]/;
const GATE = /\b(401|403)\b|unauthori[sz]ed|forbidden|signed[ -]?out|not[ -]?authenticated|requireAuth|requireUser|isAdmin|\.role\b|getSession\(|currentUser\(|verify(?:Token|Signature|Jwt)\(/i;

function conventionRoute(rel) {
  const p = rel.split(sep).join('/');
  if (/(^|\/)app\/.*\/?route\.(ts|js|mjs)$/.test(p) || /(^|\/)\+server\.(ts|js)$/.test(p)) return 'route file';
  if (/(^|\/)pages\/api\//.test(p)) return 'pages/api file';
  if (/(^|\/)functions\/.+\.(ts|js)$/.test(p)) return 'functions file';
  return '';
}

// ---------- sink rules ----------
const SINK_RULES = [
  ['html', /\b(?:innerHTML|outerHTML)\s*\+?=|insertAdjacentHTML\(|document\.write(?:ln)?\(|dangerouslySetInnerHTML|\bv-html\b|\{@html\b/],
  ['sql-text', /`[^`]*\b(?:SELECT|INSERT|UPDATE|DELETE)\b[^`]*\$\{|["'][^"']*\b(?:SELECT|INSERT INTO|UPDATE|DELETE FROM)\b[^"']*["']\s*\+/],
  ['code-exec', /\beval\(|\bnew Function\(|\bset(?:Timeout|Interval)\(\s*['"`]|\bvm\.runIn\w+\(/],
  ['shell', /\bchild_process\b|\b(?:execSync|spawnSync|execFileSync|execFile|spawn)\(|(?<![.\w$])exec\(/],
  ['file-path', /\b(?:readFile|writeFile|appendFile|createReadStream|createWriteStream|unlink|rm|rmdir|readdir|rename|copyFile|sendFile|mkdir)(?:Sync)?\(\s*(?!['"`)])/],
  ['outbound-url', /(?<![.\w$])(?:fetch|axios(?:\.(?:get|post|put|patch|delete|head|request))?|https?\.(?:get|request))\(\s*(?:[A-Za-z_$][\w$.]*\s*[,)]|`\$\{)/],
  ['redirect', /\.redirect\(\s*(?!['"])|\bLocation['"]?\s*[:,]\s*(?!['"])|\blocation\.(?:href\s*=|assign\(|replace\()\s*(?!['"])/],
  ['deserialize', /\b(?:yaml\.load|unserialize|deserialize)\(/],
  ['model-call', /chat\/completions|\/v1\/messages|generateContent|\bmessages\s*:\s*\[|\brole\s*:\s*['"](?:system|user)['"]/],
  ['cookie', /Set-Cookie|\.cookie\(\s*['"`]|['"`][\w-]+=[^'"`]*;\s*Path=/i],
  ['script-readable-token', /\b(?:localStorage|sessionStorage)\.setItem\([^)]*(?:token|jwt|session|secret|auth)/i],
  ['weak-random', /Math\.random\(\).*(?:token|secret|session|passw|otp|nonce|state|\bkey\b|\bcode\b)|(?:token|secret|session|passw|otp|nonce|state|\bkey\b|\bcode\b).*Math\.random\(\)/i],
  ['weak-hash', /createHash\(\s*['"](?:md5|sha1)['"]\s*\)/i],
  ['signature-compare', /(?:signature|hmac|digest)\w*['"\])\s]*[!=]==?\s*[\w'"]|[!=]==?\s*[\w.$\[\]'"]*(?:signature|hmac)/i],
  ['cors-wildcard', /Access-Control-Allow-Origin['"]?\s*[:,]\s*['"]\*|\borigin\s*:\s*(?:true|['"]\*['"])/],
  ['tls-off', /rejectUnauthorized\s*:\s*false|NODE_TLS_REJECT_UNAUTHORIZED/],
  ['log-sensitive', /\bconsole\.\w+\([^)]*(?:passw|token|secret|authorization|cookie|api[_-]?key|response\b|body\b)/i],
];

function cookieNote(line) {
  if (!/Path=|Max-Age=|Expires=|\.cookie\(/i.test(line)) return 'value built elsewhere: read the helper';
  const missing = ['HttpOnly', 'Secure', 'SameSite'].filter((a) => !new RegExp(a, 'i').test(line));
  return missing.length ? `not on this line: ${missing.join(', ')}` : 'HttpOnly, Secure and SameSite on this line';
}

// ---------- walk ----------
const secretFiles = [];
const files = [];
// Paths are shown relative to the current directory when the file is below it.
const shown = (full) => { const r = relative(process.cwd(), full); return r && !r.startsWith('..') ? r : full; };
function walk(dir, root) {
  let entries;
  try { entries = readdirSync(dir, { withFileTypes: true }); } catch { return; }
  for (const e of entries.sort((a, b) => a.name.localeCompare(b.name))) {
    const full = join(dir, e.name);
    if (skips.some((s) => full.includes(s))) continue;
    if (e.isSymbolicLink()) continue;
    if (e.isDirectory()) { if (!SKIP_DIRS.has(e.name)) walk(full, root); continue; }
    if (!e.isFile()) continue;
    if (SECRET_NAME.test(e.name) && !SECRET_NAME_OK.test(e.name)) { secretFiles.push(shown(full)); continue; }
    if (LOCKFILES.has(e.name) || /\.min\.(js|css)$/.test(e.name)) continue;
    const ext = extname(e.name).toLowerCase();
    if (!TEXT_EXT.has(ext) && ext !== '') continue;
    let size = 0;
    try { size = statSync(full).size; } catch { continue; }
    if (size > MAX_BYTES) continue;
    files.push({ full, rel: shown(full), ext, fromRoot: relative(root, full) });
  }
}
for (const d of dirs) walk(resolve(d), resolve(d));

// ---------- scan ----------
const entry = [];
const sinks = [];
const secrets = [];
let codeFiles = 0;

for (const f of files) {
  let text;
  try { text = readFileSync(f.full, 'utf8'); } catch { continue; }
  if (text.includes('\u0000')) continue; // binary
  const lines = text.split('\n');
  const isCode = CODE_EXT.has(f.ext);
  if (isCode) codeFiles++;
  const isTest = /(^|[\/\\])(tests?|__tests__|e2e|fixtures?)[\/\\]|\.(test|spec|check)\.[a-z]+$/i.test(f.fromRoot);

  if (only !== 'entry' && only !== 'sinks') {
    lines.forEach((line, i) => {
      if (line.length > 5000) return;
      for (const h of secretHits(line)) secrets.push({ file: f.rel, line: i + 1, rule: h.rule, name: h.name, length: h.length, test: isTest });
    });
  }
  if (!isCode) continue;

  if (only !== 'sinks' && only !== 'secrets' && !isTest) {
    const conv = conventionRoute(f.fromRoot);
    const regexVars = new Map(); // variable holding a route regex match -> its pattern
    let found = 0;
    const local = [];
    lines.forEach((line, i) => {
      if (line.length > 5000) return;
      const n = i + 1;
      const methods = [...line.matchAll(METHOD_COMPARE)].map((m) => m[1]);
      let m;
      if (i < 5 && SERVER_ACTION.test(line)) { local.push({ line: n, kind: 'route', method: 'ACTION', path: "'use server' module: every export is callable", text: '' }); found++; }
      if ((m = REGEX_ROUTE.exec(line))) regexVars.set(m[1], m[2].replace(/\\\//g, '/'));
      if ((m = ROUTE_CALL.exec(line)) && !/\bfetch\(/.test(line.slice(0, m.index))) { local.push({ line: n, kind: 'route', method: m[1].toUpperCase(), path: m[3], text: excerpt(line) }); found++; }
      else if ((m = PATH_COMPARE.exec(line))) { local.push({ line: n, kind: 'route', method: methods.join('|') || 'ANY', path: m[2], text: excerpt(line) }); found++; }
      else if ((m = PATH_PREFIX.exec(line))) { local.push({ line: n, kind: 'route', method: methods.join('|') || 'ANY', path: m[2] + '*', text: excerpt(line) }); found++; }
      else if (methods.length) {
        for (const [name, pattern] of regexVars) {
          if (new RegExp(`\\b${name.replace(/\$/g, '\\$')}\\b`).test(line) && !REGEX_ROUTE.test(line)) { local.push({ line: n, kind: 'route', method: methods.join('|'), path: `/${pattern}/`, text: excerpt(line) }); found++; }
        }
      }
      if ((m = HANDLER_EXPORT.exec(line)) && conv) { local.push({ line: n, kind: 'route', method: m[1], path: `(${conv})`, text: excerpt(line) }); found++; }
      if ((m = RUNTIME_HANDLER.exec(line))) { local.push({ line: n, kind: 'handler', method: m[1], path: 'runtime handler', text: excerpt(line) }); found++; }
      if ((m = EVENT_HANDLER.exec(line))) { local.push({ line: n, kind: 'handler', method: m[1], path: 'event listener', text: excerpt(line) }); found++; }
      if (GATE.test(line) && !/^\s*(\/\/|\*|import\b|(?:export\s+)?(?:async\s+)?function\b)/.test(line)) local.push({ line: n, kind: 'gate', method: 'GATE', path: '', text: excerpt(line) });
    });
    if (found) for (const e of local) entry.push({ file: f.rel, ...e });
  }

  if (only !== 'entry' && only !== 'secrets' && !isTest) {
    lines.forEach((line, i) => {
      if (line.length > 5000 || /^\s*(\/\/|\*)/.test(line)) return;
      for (const [rule, re] of SINK_RULES) {
        if (!re.test(line)) continue;
        sinks.push({ file: f.rel, line: i + 1, rule, note: rule === 'cookie' ? cookieNote(line) : '', text: excerpt(line) });
      }
    });
  }
}

// ---------- output ----------
const summary = {
  filesRead: files.length, codeFiles, secretFilesNotOpened: secretFiles.length,
  entryPoints: entry.filter((e) => e.kind !== 'gate').length, gates: entry.filter((e) => e.kind === 'gate').length,
  sinks: sinks.length, secretMatches: secrets.length,
};
if (asJson) {
  console.log(JSON.stringify({ summary, secretFiles, entry, sinks, secrets }, null, 2));
  process.exit(0);
}

const pad = (s, n) => String(s).padEnd(n);
console.log(`trust-scan: ${summary.filesRead} text files read (${codeFiles} JS/TS), ${secretFiles.length} secret-named files not opened`);

if (!only || only === 'entry') {
  console.log(`\nENTRY POINTS (${summary.entryPoints}) and gate lines (${summary.gates}), in file order`);
  let last = '';
  for (const e of entry) {
    if (e.file !== last) { console.log(`\n  ${e.file}`); last = e.file; }
    if (e.kind === 'gate') console.log(`    ${pad(e.line, 5)} ${pad('-- gate', 9)} ${e.text}`);
    else console.log(`    ${pad(e.line, 5)} ${pad(e.method, 9)} ${e.path}`);
  }
  if (!entry.length) console.log('  none recognised (routes may be declared by a framework convention this script does not know)');
}

if (!only || only === 'sinks') {
  console.log(`\nSINKS (${sinks.length}), grouped by rule`);
  const rules = [...new Set(sinks.map((s) => s.rule))];
  for (const rule of SINK_RULES.map(([r]) => r).filter((r) => rules.includes(r))) {
    const group = sinks.filter((s) => s.rule === rule);
    console.log(`\n  ${rule} (${group.length})`);
    for (const s of group) console.log(`    ${s.file}:${s.line}  ${s.note ? `[${s.note}] ` : ''}${s.text}`);
  }
  if (!sinks.length) console.log('  none matched');
}

if (!only || only === 'secrets') {
  console.log(`\nSECRETS (${secrets.length} pattern matches; values are not printed)`);
  for (const s of secrets) console.log(`  ${s.file}:${s.line}  ${pad(s.rule, 20)} ${s.name ? `name=${s.name} ` : ''}length=${s.length}${s.test ? '  (test or fixture path)' : ''}`);
  if (!secrets.length) console.log('  no pattern matched');
  console.log(`\nSECRET-NAMED FILES (${secretFiles.length}; not opened)`);
  for (const f of secretFiles) console.log(`  ${f}`);
  if (secretFiles.length) console.log('  check each with: git ls-files --error-unmatch <file>   (prints the name only if git tracks it)');
}
