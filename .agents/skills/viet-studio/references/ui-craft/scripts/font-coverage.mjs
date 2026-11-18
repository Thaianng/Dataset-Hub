#!/usr/bin/env node
// Does a Google Fonts family cover Vietnamese (or another subset)?
//   node font-coverage.mjs "Bricolage Grotesque" "Instrument Serif" [--subset=vietnamese]
// Asks the Google Fonts CSS API for each family and looks for the subset's block.
// Exit code 0 when every family covers the subset, 1 when one does not, 2 on a network error.
const args = process.argv.slice(2);
const subset = (args.find(a => a.startsWith('--subset=')) || '--subset=vietnamese').split('=')[1];
const families = args.filter(a => !a.startsWith('--'));
if (!families.length) { console.error('usage: node font-coverage.mjs "<Family>" ["<Family>" ...] [--subset=vietnamese]'); process.exit(2); }
const UA = 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36';
let missing = 0, failed = 0;
for (const family of families) {
  const url = 'https://fonts.googleapis.com/css2?family=' + encodeURIComponent(family).replace(/%20/g, '+') + '&display=swap';
  try {
    const res = await fetch(url, { headers: { 'User-Agent': UA } });
    if (res.status === 400) { console.log(`${family}: not on Google Fonts under this name`); missing++; continue; }
    if (!res.ok) { console.log(`${family}: HTTP ${res.status}`); failed++; continue; }
    const css = await res.text();
    const subsets = [...new Set([...css.matchAll(/\/\*\s*([a-z0-9-]+)\s*\*\//g)].map(m => m[1]))];
    const ok = subsets.includes(subset);
    if (!ok) missing++;
    console.log(`${family}: ${ok ? 'covers' : 'DOES NOT cover'} ${subset} (subsets: ${subsets.join(', ') || 'none listed'})`);
  } catch (e) { console.log(`${family}: could not check (${e.message})`); failed++; }
}
process.exit(failed ? 2 : missing ? 1 : 0);
