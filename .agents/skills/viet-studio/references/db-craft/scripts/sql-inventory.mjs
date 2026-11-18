#!/usr/bin/env node
// Inventory of SQL statements written as string literals in source files. Node standard library only, read-only.
//
//   node sql-inventory.mjs <source file or dir> [...] [--migrations <dir of .sql files>] [--flagged] [--json]
//
// For every SQL string it finds: file and line, verb, tables, whether the result is bounded, and flags.
// With --migrations it also reads CREATE TABLE / CREATE INDEX / ALTER TABLE from the .sql files (in name order)
// and checks each statement's filters and ORDER BY against the indexes declared there.
// no-owner-filter marks a statement on a table with an owner column (user_id, account_id, tenant_id, ...) that never filters on it:
// right for a cron job or a queue worker, a leak when the id came from a request.
// It reads text. It runs nothing and connects to nothing: every flag is a candidate to confirm with a query plan.

import { readFileSync, readdirSync, statSync, existsSync } from 'node:fs';
import { join, relative, extname } from 'node:path';

const EXT = new Set(['.ts', '.tsx', '.js', '.jsx', '.mjs', '.cjs', '.py', '.go', '.rb', '.php', '.java', '.kt', '.rs', '.cs']);
const SKIP_DIR = new Set(['node_modules', 'dist', 'build', 'out', 'vendor', 'coverage', '__pycache__', 'target']);
const START = /^\s*(SELECT\s|INSERT\s+(OR\s+\w+\s+)?INTO\s|REPLACE\s+INTO\s|UPDATE\s+[\w."`\[\]]+\s+SET\s|DELETE\s+FROM\s|WITH\s+(RECURSIVE\s+)?\w+\s*(\(|AS\b))/i;
const AGG = /\b(count|sum|min|max|avg|total|group_concat|string_agg|json_group_array|bool_or|bool_and)\s*\(/i;
const OWNER_COLS = ['user_id', 'owner_id', 'account_id', 'tenant_id', 'org_id', 'organization_id', 'team_id', 'workspace_id'];
const KEYWORDS = new Set(['where', 'on', 'join', 'left', 'right', 'inner', 'outer', 'cross', 'full', 'natural', 'group', 'order', 'limit', 'set', 'using', 'returning', 'union', 'values', 'as', 'having', 'indexed', 'not', 'select']);

const args = process.argv.slice(2);
const opt = { json: false, flagged: false, migrations: null, paths: [] };
for (let i = 0; i < args.length; i++) {
  if (args[i] === '--json') opt.json = true;
  else if (args[i] === '--flagged') opt.flagged = true;
  else if (args[i] === '--migrations') opt.migrations = args[++i];
  else if (args[i].startsWith('--')) usage();
  else opt.paths.push(args[i]);
}
if (opt.paths.length === 0 || opt.paths.some((p) => !existsSync(p)) || (opt.migrations && !existsSync(opt.migrations))) usage();
function usage() {
  console.error('usage: node sql-inventory.mjs <source file or dir> [...] [--migrations <dir>] [--flagged] [--json]');
  process.exit(2);
}

// ---------- small text helpers
const norm = (s) => s.replace(/\s+/g, ' ').trim();
const ident = (s) => s.replace(/["`\[\]]/g, '').toLowerCase();
const exprKey = (s) => s.toLowerCase().replace(/["`\s]/g, '');
function splitTop(text, isSep) { // split at separators that are outside parentheses and quotes
  const parts = [];
  let depth = 0, quote = '', from = 0;
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (quote) { if (c === quote) quote = ''; continue; }
    if (c === "'" || c === '"') quote = c;
    else if (c === '(') depth++;
    else if (c === ')') depth--;
    else if (depth === 0) { const n = isSep(text, i); if (n) { parts.push(text.slice(from, i)); from = i + n; i += n - 1; } }
  }
  parts.push(text.slice(from));
  return parts.map((p) => p.trim()).filter(Boolean);
}
const commaSep = (t, i) => (t[i] === ',' ? 1 : 0);
const wordSep = (word) => (t, i) => (t.slice(i, i + word.length + 2).toLowerCase() === ` ${word} ` ? word.length + 2 : 0);
function closeParen(text, open) { // index of the parenthesis matching text[open]
  let depth = 0, quote = '';
  for (let i = open; i < text.length; i++) {
    const c = text[i];
    if (quote) { if (c === quote) quote = ''; continue; }
    if (c === "'" || c === '"') quote = c;
    else if (c === '(') depth++;
    else if (c === ')' && --depth === 0) return i;
  }
  return -1;
}

// ---------- schema from migration files
const schema = { tables: new Map(), files: 0 };
const table = (name) => {
  const k = ident(name);
  if (!schema.tables.has(k)) schema.tables.set(k, { name: k, columns: new Set(), rowid: null, indexes: [], fks: [] });
  return schema.tables.get(k);
};
function readSchema(dir) {
  const files = readdirSync(dir).filter((f) => f.endsWith('.sql')).sort();
  schema.files = files.length;
  for (const f of files) {
    const sql = readFileSync(join(dir, f), 'utf8').replace(/--[^\n]*/g, '').replace(/\/\*[\s\S]*?\*\//g, '');
    for (const raw of sql.replace(/CREATE\s+TRIGGER[\s\S]*?\bEND\s*;/gi, '').split(';')) {
      const st = norm(raw);
      let m;
      if ((m = /^CREATE\s+(?:TEMP\w*\s+)?TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?([\w."`\[\]]+)\s*\(/i.exec(st))) {
        const t = table(m[1]), open = st.indexOf('(', m[0].length - 1), close = closeParen(st, open);
        for (const item of splitTop(st.slice(open + 1, close), commaSep)) {
          const def = item.replace(/^CONSTRAINT\s+\S+\s+/i, '');
          let c;
          if ((c = /^PRIMARY\s+KEY\s*\(([^)]*)\)/i.exec(def))) t.indexes.push({ name: 'PRIMARY KEY', cols: cols(c[1]), unique: true });
          else if ((c = /^UNIQUE\s*\(([^)]*)\)/i.exec(def))) t.indexes.push({ name: 'UNIQUE', cols: cols(c[1]), unique: true });
          else if ((c = /^FOREIGN\s+KEY\s*\(([^)]*)\)\s*REFERENCES\s+([\w."`\[\]]+)/i.exec(def))) t.fks.push({ cols: cols(c[1]).map((x) => x.col), parent: ident(c[2]) });
          else if (!/^CHECK\b/i.test(def)) addColumn(t, def);
        }
      } else if ((m = /^ALTER\s+TABLE\s+(?:ONLY\s+)?([\w."`\[\]]+)\s+ADD\s+(?:COLUMN\s+)?(?:IF\s+NOT\s+EXISTS\s+)?(?!CONSTRAINT\b)(.+)$/i.exec(st))) addColumn(table(m[1]), m[2]);
      else if ((m = /^ALTER\s+TABLE\s+([\w."`\[\]]+)\s+RENAME\s+COLUMN\s+(\S+)\s+TO\s+(\S+)/i.exec(st))) {
        const t = table(m[1]), a = ident(m[2]), b = ident(m[3]);
        if (t.columns.delete(a)) t.columns.add(b);
        if (t.rowid === a) t.rowid = b;
        for (const ix of t.indexes) for (const c of ix.cols) if (c.col === a) c.col = b;
        for (const fk of t.fks) fk.cols = fk.cols.map((c) => (c === a ? b : c));
      } else if ((m = /^ALTER\s+TABLE\s+([\w."`\[\]]+)\s+RENAME\s+TO\s+(\S+)/i.exec(st))) {
        const t = schema.tables.get(ident(m[1]));
        if (t) { schema.tables.delete(t.name); t.name = ident(m[2]); schema.tables.set(t.name, t); for (const o of schema.tables.values()) for (const fk of o.fks) if (fk.parent === ident(m[1])) fk.parent = t.name; }
      } else if ((m = /^ALTER\s+TABLE\s+([\w."`\[\]]+)\s+DROP\s+(?:COLUMN\s+)?(?!CONSTRAINT\b)(\S+)/i.exec(st))) table(m[1]).columns.delete(ident(m[2]));
      else if ((m = /^DROP\s+TABLE\s+(?:IF\s+EXISTS\s+)?([\w."`\[\]]+)/i.exec(st))) schema.tables.delete(ident(m[1]));
      else if ((m = /^DROP\s+INDEX\s+(?:CONCURRENTLY\s+)?(?:IF\s+EXISTS\s+)?([\w."`\[\]]+)/i.exec(st))) { for (const t of schema.tables.values()) t.indexes = t.indexes.filter((ix) => ix.name !== ident(m[1])); }
      else if ((m = /^CREATE\s+(UNIQUE\s+)?INDEX\s+(?:CONCURRENTLY\s+)?(?:IF\s+NOT\s+EXISTS\s+)?([\w."`\[\]]+)\s+ON\s+(?:ONLY\s+)?([\w."`\[\]]+)\s*(?:USING\s+\w+\s*)?\(/i.exec(st))) {
        const open = m[0].length - 1, close = closeParen(st, open), where = /\bWHERE\b(.+)$/i.exec(st.slice(close + 1));
        table(m[3]).indexes.push({ name: ident(m[2]), cols: cols(st.slice(open + 1, close)), unique: !!m[1], where: where ? norm(where[1]) : null });
      }
    }
  }
}
function cols(list) {
  return splitTop(list, commaSep).map((c) => {
    const bare = c.replace(/\s+(ASC|DESC)\b/i, '').replace(/\s+COLLATE\s+\S+/i, '').replace(/\s+NULLS\s+(FIRST|LAST)/i, '').trim();
    return /^["`\[]?\w+["`\]]?$/.test(bare) ? { col: ident(bare) } : { expr: exprKey(bare), text: bare };
  });
}
function addColumn(t, def) {
  const m = /^(["`\[]?\w+["`\]]?)\s*(.*)$/s.exec(def);
  if (!m) return;
  const name = ident(m[1]), rest = m[2];
  t.columns.add(name);
  if (/\bPRIMARY\s+KEY\b/i.test(rest)) { t.indexes.push({ name: 'PRIMARY KEY', cols: [{ col: name }], unique: true }); if (/^INT(EGER)?\b/i.test(rest) || /SERIAL|IDENTITY/i.test(rest)) t.rowid = name; }
  else if (/\bUNIQUE\b/i.test(rest)) t.indexes.push({ name: 'UNIQUE', cols: [{ col: name }], unique: true });
  const fk = /\bREFERENCES\s+([\w."`\[\]]+)/i.exec(rest);
  if (fk) t.fks.push({ cols: [name], parent: ident(fk[1]) });
}

// ---------- SQL strings in source files
function sourceFiles(p) {
  if (statSync(p).isFile()) return [p];
  const out = [];
  for (const e of readdirSync(p)) {
    if (e.startsWith('.') || SKIP_DIR.has(e)) continue;
    const full = join(p, e), st = statSync(full);
    if (st.isDirectory()) out.push(...sourceFiles(full));
    else if (EXT.has(extname(e)) && !e.endsWith('.d.ts') && st.size < 2e6) out.push(full);
  }
  return out;
}
function readLiteral(text, at) { // at = index of the opening quote; returns { body, end, pieces } or null
  const q = text.startsWith('"""', at) || text.startsWith("'''", at) ? text.slice(at, at + 3) : text[at];
  const multi = q.length === 3 || q === '`';
  let i = at + q.length, body = '';
  const pieces = [];
  while (i < text.length) {
    if (text.startsWith(q, i)) return { body, end: i + q.length, pieces };
    const c = text[i];
    if (c === '\\') { body += text[i + 1] === 'n' || text[i + 1] === 't' ? ' ' : text[i + 1] ?? ''; i += 2; continue; }
    if (c === '\n' && !multi) return null;
    if (q === '`' && c === '$' && text[i + 1] === '{') {
      let depth = 1, j = i + 2;
      while (j < text.length && depth > 0) { if (text[j] === '{') depth++; else if (text[j] === '}') depth--; j++; }
      pieces.push(text.slice(i + 2, j - 1).trim());
      body += `\u0001${pieces.length - 1}\u0001`;
      i = j; continue;
    }
    body += c; i++;
  }
  return null;
}
function statementsIn(file, text) {
  const found = [];
  const constants = new Map();
  for (const m of text.matchAll(/\b(?:const|let|var|final|static)?\s*([A-Z][A-Z0-9_]{2,})\s*(?::\s*\w+\s*)?=\s*(?=['"`])/g)) {
    const lit = readLiteral(text, m.index + m[0].length);
    if (lit && lit.pieces.length === 0) constants.set(m[1], lit.body);
  }
  const re = /(["'`])/g;
  let m, skipTo = 0;
  while ((m = re.exec(text))) {
    if (m.index < skipTo || !START.test(text.slice(m.index + 1, m.index + 80).replace(/^(""|'')/, ''))) continue;
    let lit = readLiteral(text, m.index);
    if (!lit) continue;
    const interpolation = [];
    const prefix = text.slice(Math.max(0, m.index - 2), m.index);
    let sql = '', end = lit.end;
    const resolve = (l) => l.body.replace(/\u0001(\d+)\u0001/g, (_, n) => {
      const e = l.pieces[+n];
      if (constants.has(e)) return constants.get(e);
      interpolation.push('${' + e + '}');
      return ' __EXPR__ ';
    });
    sql = resolve(lit);
    if (/[fF]$/.test(prefix) && /\{[^{}]+\}/.test(sql)) interpolation.push('f-string ' + sql.match(/\{[^{}]+\}/)[0]);
    for (;;) { // follow "'...' + next" chains
      const tail = /^\s*\+\s*/.exec(text.slice(end, end + 400));
      if (!tail) break;
      const next = end + tail[0].length;
      if (/["'`]/.test(text[next])) { lit = readLiteral(text, next); if (!lit) break; sql += resolve(lit); end = lit.end; continue; }
      const e = /^[\w.$\[\]()]+/.exec(text.slice(next, next + 120));
      if (!e) break;
      if (constants.has(e[0])) sql += constants.get(e[0]); else { interpolation.push('+ ' + e[0]); sql += ' __EXPR__ '; }
      end = next + e[0].length;
    }
    if (/^\s*\.format\s*\(|^\s*%\s*[\w(]/.test(text.slice(end, end + 40))) interpolation.push(/^\s*\./.test(text.slice(end, end + 12)) ? '.format(...)' : '% formatting');
    sql = norm(sql);
    if (/^SELECT\s/i.test(sql) && !/[?=(*,$%:]|__EXPR__|\bFROM\b/.test(sql) && !/^select\s+\w+(\s*,\s*\w+)*\s+from\s+\w+$/i.test(sql)) continue; // prose such as 'Select a plan from the list'
    found.push({ file, line: text.slice(0, m.index).split('\n').length, sql, interpolation });
    skipTo = end;
  }
  return found;
}

// ---------- analysis of one statement
function blocksOf(sql) { // the statement with each (SELECT ...) replaced by (__SUB__), then each subquery the same way
  const out = [];
  const walk = (text, top) => {
    let rest = '', i = 0;
    for (;;) {
      const m = /\(\s*SELECT\b/i.exec(text.slice(i));
      if (!m) break;
      const open = i + m.index, close = closeParen(text, open);
      if (close < 0) break;
      rest += text.slice(i, open) + '(__SUB__)';
      walk(text.slice(open + 1, close), false);
      i = close + 1;
    }
    out.push({ top, text: rest + text.slice(i) });
  };
  walk(sql, true);
  return out.reverse();
}
function analyse(st) {
  const sql = st.sql, flags = [], notes = [];
  const verb = (/^\s*(\w+)/.exec(sql)?.[1] ?? '').toUpperCase();
  const tables = new Set();
  let bounded = null, top = null;
  for (const b of blocksOf(sql)) {
    const t = b.text, alias = new Map();
    for (const m of t.matchAll(/\b(?:FROM|JOIN|INTO|UPDATE)\s+(?!\(|__)([\w."`\[\]]+)(?:\s+(?:AS\s+)?(\w+))?/gi)) {
      const name = ident(m[1]);
      if (KEYWORDS.has(name)) continue;
      tables.add(name); alias.set(name, name);
      if (m[2] && !KEYWORDS.has(m[2].toLowerCase())) alias.set(m[2].toLowerCase(), name);
    }
    const local = [...new Set(alias.values())];
    const filt = new Map(local.map((n) => [n, { eq: new Set(), range: new Set(), in: new Set(), other: new Set(), joined: new Set(), wrapped: [] }]));
    const owner = (q, col) => {
      if (q) return alias.get(q.toLowerCase()) ?? null;
      if (local.length === 1) return local[0];
      const having = local.filter((n) => schema.tables.get(n)?.columns.has(col));
      return having.length === 1 ? having[0] : null;
    };
    const where = /\bWHERE\b(.*?)(?=\bGROUP\s+BY\b|\bORDER\s+BY\b|\bLIMIT\b|\bRETURNING\b|\bHAVING\b|\bON\s+CONFLICT\b|$)/is.exec(t)?.[1] ?? '';
    const ons = [...t.matchAll(/\bON\b(?!\s+CONFLICT)(.*?)(?=\b(?:LEFT|RIGHT|INNER|CROSS|FULL)?\s*JOIN\b|\bWHERE\b|\bGROUP\s+BY\b|\bORDER\s+BY\b|\bLIMIT\b|$)/gis)].map((m) => m[1]);
    if (splitTop(where, wordSep('or')).length > 1) notes.push('OR at the top of WHERE: each branch needs its own index');
    for (const term of [where, ...ons].flatMap((w) => splitTop(w, wordSep('and')))) {
      let m;
      if ((m = /^(?:(\w+)\.)?(\w+)\s*(=|==|<=|>=|<>|!=|<|>|\bIS\s+NOT\b|\bIS\b|\bNOT\s+IN\b|\bIN\b|\bNOT\s+LIKE\b|\bLIKE\b|\bGLOB\b|\bILIKE\b|\bBETWEEN\b)\s*(.*)$/is.exec(term)) && !/^\s*\(/.test(term.slice((m[1] ? m[1].length + 1 : 0) + m[2].length))) {
        const col = m[2].toLowerCase(), op = m[3].toUpperCase().replace(/\s+/g, ' '), rhs = m[4], who = owner(m[1], col);
        const f = who && filt.get(who);
        if (f) {
          if (op === '=' || op === '==' || op === 'IS') f.eq.add(col);
          else if (op === 'IN') f.in.add(col);
          else if (['<', '<=', '>', '>=', 'BETWEEN'].includes(op)) f.range.add(col);
          else f.other.add(col);
        }
        if (/LIKE/.test(op)) {
          if (/^'[%_]/.test(rhs)) flags.push(`leading-wildcard: ${col} ${op} ${rhs.slice(0, 20)}`);
          else notes.push(`${col} ${op} ...: a prefix match seeks an index only under engine-specific collation rules; a range (>= and <) always can`);
        }
        const other = /^(\w+)\.(\w+)\s*$/.exec(rhs); // join condition: the other side is filtered too
        if (other && (op === '=' || op === '==')) { const o = filt.get(alias.get(other[1].toLowerCase())); o?.eq.add(other[2].toLowerCase()); o?.joined.add(other[2].toLowerCase()); if (f) f.joined.add(col); }
      } else if ((m = /^(\w+)\s*\(/.exec(term)) && !/^(exists|not)$/i.test(m[1])) {
        const close = closeParen(term, m[0].length - 1), expr = term.slice(0, close + 1), inner = [...expr.matchAll(/(?:(\w+)\.)?\b([a-z_]\w*)\b(?!\s*\()/gi)];
        for (const c of inner) { const who = owner(c[1], c[2].toLowerCase()); if (who && (schema.tables.size === 0 || schema.tables.get(who)?.columns.has(c[2].toLowerCase()))) { filt.get(who).wrapped.push(expr); break; } }
      }
    }
    // a table that carries an owner column, read or changed with no filter on it anywhere in this block (a join to a scoped table counts)
    const ownerCols = (n) => OWNER_COLS.filter((c) => schema.tables.get(n)?.columns.has(c));
    const scoped = (n) => { const f = filt.get(n); return ownerCols(n).some((c) => f.eq.has(c) || f.in.has(c)); };
    if (opt.migrations && ['SELECT', 'WITH', 'UPDATE', 'DELETE'].includes(verb) && /\bWHERE\b/i.test(t) && !local.some(scoped))
      for (const n of local) if (ownerCols(n).length) flags.push(`no-owner-filter: ${n} has ${ownerCols(n).join(', ')} and this statement does not filter on it`);
    for (const [name, f] of filt) {
      const def = schema.tables.get(name);
      for (const expr of new Set(f.wrapped)) {
        const key = exprKey(expr.replace(new RegExp(`\\b(${[...alias.keys()].join('|')})\\.`, 'gi'), ''));
        if (!def?.indexes.some((ix) => ix.cols.some((c) => c.expr === key))) flags.push(`fn-on-column: ${expr}`);
      }
      if (!opt.migrations) continue;
      if (!def) { notes.push(`table ${name} is not in the migrations`); continue; }
      const filtered = new Set([...f.eq, ...f.range, ...f.in, ...f.other]);
      const seekable = new Set([...f.eq, ...f.range, ...f.in]);
      if (filtered.size || f.wrapped.length) {
        const usable = def.indexes.filter((ix) => ix.cols[0].col && seekable.has(ix.cols[0].col));
        if (usable.length === 0) flags.push(`no-index: ${name}(${[...filtered].join(', ') || 'expression only'})`);
        else {
          const best = usable.map((ix) => { let n = 0; while (n < ix.cols.length && f.eq.has(ix.cols[n].col)) n++; if (n < ix.cols.length && (f.range.has(ix.cols[n].col) || f.in.has(ix.cols[n].col))) n++; return { ix, n: Math.max(n, 1) }; }).sort((a, b) => b.n - a.n || f.joined.has(a.ix.cols[0].col) - f.joined.has(b.ix.cols[0].col))[0];
          const left = [...filtered].filter((c) => !f.joined.has(c) && !best.ix.cols.slice(0, best.n).some((x) => x.col === c));
          notes.push(`${name}: likely ${best.ix.name}(${best.ix.cols.slice(0, best.n).map((c) => c.col).join(', ')})${best.ix.where ? ' [partial]' : ''}${left.length ? `, then filters rows on ${left.join(', ')}` : ''}`);
        }
      }
    }
    if (!b.top) continue;
    top = { t, local, filt };
    if (/(?:\bSELECT|,)\s*(?:DISTINCT\s+)?(?:\w+\.)?\*\s*(?:,|\bFROM\b)/i.test(sql)) flags.push('select-star');
    const fullKey = (name) => { const def = schema.tables.get(name), f = filt.get(name); return !!def && def.indexes.some((ix) => ix.unique && !ix.where && ix.cols.every((c) => c.col && f.eq.has(c.col))); };
    if (verb === 'SELECT' || verb === 'WITH') {
      const list = /^\s*SELECT\b(.*?)(?=\bFROM\b|$)/is.exec(t)?.[1] ?? '';
      if (/\bLIMIT\b/i.test(t)) bounded = 'limit';
      else if (local.length === 0) bounded = 'single row (no FROM)';
      else if (AGG.test(list)) bounded = /\bGROUP\s+BY\b/i.test(t) ? 'one row per group' : 'aggregate';
      else if (local.every(fullKey)) bounded = 'key equality';
      else { bounded = 'NO'; flags.push('unbounded'); }
      const order = /\bORDER\s+BY\b(.*?)(?=\bLIMIT\b|$)/is.exec(t)?.[1];
      if (order && opt.migrations && local.length === 1 && schema.tables.has(local[0]) && !['aggregate', 'one row per group', 'key equality'].includes(bounded)) {
        const want = splitTop(order, commaSep).map((o) => /^(?:\w+\.)?(\w+)(?:\s+(ASC|DESC))?$/i.exec(o));
        const def = schema.tables.get(local[0]), eq = filt.get(local[0]).eq;
        const dirs = new Set(want.map((w) => (w?.[2] ?? 'ASC').toUpperCase()));
        const need = want.every(Boolean) ? want.map((w) => w[1].toLowerCase()).filter((c) => !eq.has(c)) : null;
        const serves = (ixCols) => { const rest = ixCols.filter((c) => !eq.has(c)); return need.every((c, i) => rest[i] === c); };
        const candidates = [...def.indexes.map((ix) => (ix.where || ix.cols.some((c) => !c.col) ? null : [...ix.cols.map((c) => c.col), ...(def.rowid ? [def.rowid] : [])])), def.rowid ? [def.rowid] : null].filter(Boolean);
        const leadOk = (ixCols) => ixCols.length > 0 && (eq.size ? eq.has(ixCols[0]) : need[0] === ixCols[0]);
        if (!need) notes.push('ORDER BY an expression: sorted after the rows are fetched');
        else if (need.length && (dirs.size > 1 || !candidates.some((c) => leadOk(c) && serves(c)))) flags.push(`sort: ORDER BY ${norm(order)} is not the index order after the equality columns`);
      }
    } else if (verb === 'UPDATE' || verb === 'DELETE') {
      if (!/\bWHERE\b/i.test(t)) flags.push('no-where');
      else bounded = local.some(fullKey) ? 'key equality' : 'filter';
    }
  }
  if (st.interpolation.length) flags.push(`interpolation: ${st.interpolation.join(' ')}`);
  return { file: st.file, line: st.line, verb, tables: [...tables], bounded, flags, notes: [...new Set(notes)], sql };
}

// ---------- run
if (opt.migrations) readSchema(opt.migrations);
const shown = (f) => { const r = relative(process.cwd(), f); return r && !r.startsWith('..') ? r : f; };
const results = [];
for (const p of opt.paths) for (const f of sourceFiles(p)) for (const st of statementsIn(shown(f), readFileSync(f, 'utf8'))) results.push(analyse(st));
const fkGaps = [];
for (const t of schema.tables.values()) for (const fk of t.fks) if (!t.indexes.some((ix) => ix.cols[0].col === fk.cols[0] && !ix.where)) fkGaps.push(`${t.name}(${fk.cols.join(', ')}) -> ${fk.parent}`);
const counts = {};
for (const r of results) for (const f of r.flags) { const k = f.split(':')[0]; counts[k] = (counts[k] ?? 0) + 1; }

if (opt.json) {
  console.log(JSON.stringify({ statements: results, summary: { statements: results.length, flagged: results.filter((r) => r.flags.length).length, flags: counts }, schema: { files: schema.files, tables: [...schema.tables.keys()], foreignKeysWithoutIndex: fkGaps } }, null, 2));
} else {
  for (const r of results) {
    if (opt.flagged && r.flags.length === 0) continue;
    console.log(`${r.file}:${r.line}  ${r.verb} ${r.tables.join(', ') || '-'}${r.bounded ? `  [bounded: ${r.bounded}]` : ''}`);
    console.log(`    ${r.sql.length > 150 ? r.sql.slice(0, 147) + '...' : r.sql}`);
    for (const f of r.flags) console.log(`    FLAG ${f}`);
    for (const n of r.notes) console.log(`    note ${n}`);
  }
  console.log(`\n${results.length} statements, ${results.filter((r) => r.flags.length).length} with flags` + (Object.keys(counts).length ? ': ' + Object.entries(counts).map(([k, v]) => `${k} ${v}`).join(', ') : ''));
  if (opt.migrations) {
    console.log(`schema: ${schema.tables.size} tables from ${schema.files} migration files`);
    for (const g of fkGaps) console.log(`    FLAG fk-no-index: ${g} (a delete or key update on the parent scans this table)`);
  } else console.log('no --migrations given: index and ORDER BY checks were skipped');
}
