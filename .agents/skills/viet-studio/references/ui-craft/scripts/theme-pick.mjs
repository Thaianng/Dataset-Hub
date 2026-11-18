#!/usr/bin/env node
// Rank the fifty theme files in references/themes/ against a brief.
//   node theme-pick.mjs "coffee roaster, small batch, craft, warm"      top five matches
//   node theme-pick.mjs "fintech ledger" --n=3 --paper=dark              filter by paper: light | mid | dark
//   node theme-pick.mjs "festival poster" --vi                           also print the Vietnamese font swaps
//   node theme-pick.mjs --list                                           every theme, one line each
// Keywords in the index are English, so describe the subject in English nouns even for a Vietnamese brief.
// The score counts keyword phrases found in the brief (3 each) and brief words found in the theme's
// genre, name and material line (1 each). It is a shortlist, not a decision: open the two or three
// top files and their pictures, then choose.
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const dir = path.join(path.dirname(fileURLToPath(import.meta.url)), '..', 'references', 'themes');
const themes = JSON.parse(fs.readFileSync(path.join(dir, 'index.json'), 'utf8')).themes;
const vi = JSON.parse(fs.readFileSync(path.join(dir, 'vietnamese.json'), 'utf8')).themes;

const args = process.argv.slice(2);
const flag = name => { const a = args.find(x => x === `--${name}` || x.startsWith(`--${name}=`)); return a ? (a.includes('=') ? a.split('=')[1] : true) : undefined; };
const brief = args.filter(a => !a.startsWith('--')).join(' ').toLowerCase();
const n = Number(flag('n')) || 5, paper = flag('paper'), genre = flag('genre'), showVi = flag('vi'), list = flag('list');

if (!brief && !list) { console.error('usage: node theme-pick.mjs "<subject in English nouns>" [--n=5] [--paper=light|mid|dark] [--genre=<genre>] [--vi] | --list'); process.exit(2); }

const words = [...new Set(brief.split(/[^a-z0-9]+/).filter(w => w.length > 2))];
const has = (hay, needle) => new RegExp(`(^|[^a-z0-9])${needle.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}([^a-z0-9]|$)`).test(hay);

let rows = themes.map(t => {
  const hits = t.keywords.filter(k => has(brief, k.toLowerCase()));
  const soft = words.filter(w => has(`${t.genre} ${t.name} ${t.material}`.toLowerCase(), w) && !hits.some(h => h.includes(w)));
  return { t, score: hits.length * 3 + soft.length, hits: [...hits, ...soft] };
});
if (paper) rows = rows.filter(r => r.t.paper.band === paper);
if (genre) rows = rows.filter(r => r.t.genre === genre);
if (list) rows.sort((a, b) => a.t.slug.localeCompare(b.t.slug));
else rows = rows.sort((a, b) => b.score - a.score || a.t.slug.localeCompare(b.t.slug)).slice(0, n);

if (!list && rows.every(r => r.score === 0)) console.log('No keyword matched. Showing the first themes by name; rephrase the subject in plain English nouns or use --list.\n');

for (const { t, score, hits } of rows) {
  const v = vi[t.slug];
  const viLine = v.covers ? 'Vietnamese: all faces cover it' : `Vietnamese: swap ${Object.entries(v.swap).map(([a, b]) => `${a} -> ${b}`).join(', ')}`;
  if (list) { console.log(`${t.slug.padEnd(12)} ${t.genre.padEnd(15)} ${t.paper.band.padEnd(5)} ${t.display.face.padEnd(30)} ${v.covers ? 'vi ok ' : 'vi swap'}`); continue; }
  console.log(`${t.name} (${t.slug})  score ${score}${hits.length ? `  [${hits.join(', ')}]` : ''}`);
  console.log(`  ${t.genre}, ${t.paper.band} paper, ${t.posture}; display ${t.display.face}`);
  console.log(`  ${t.material}`);
  if (showVi || !v.covers) console.log(`  ${viLine}`);
  console.log(`  read: references/themes/${t.slug}.md   picture: references/themes/${t.slug}.jpg\n`);
}
