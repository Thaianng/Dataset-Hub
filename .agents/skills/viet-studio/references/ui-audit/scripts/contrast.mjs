#!/usr/bin/env node
// WCAG 2.x contrast for colour pairs. No dependencies.
//
//   node contrast.mjs "#6b7280" "#ffffff"                 one pair: foreground, background
//   node contrast.mjs "#777" "#fff" "oklch(60% 0.1 250)" "#111"   several pairs
//   node contrast.mjs --file pairs.txt                    one pair per line: fg | bg | optional label
//   node contrast.mjs --suggest "#9ca3af" "#fff"          also print the nearest passing foreground
//
// Options: --min <ratio>   threshold for the exit code and for --suggest (default 4.5)
//          --base <colour> what a translucent background sits on (default #fff)
//          --json          machine-readable output
//
// Accepts hex (3, 4, 6, 8 digits), rgb()/rgba(), hsl()/hsla(), oklch(), white, black.
// A translucent foreground is composited over the background before measuring.
// Exit code 1 when any pair is below --min, 2 on a usage or parse error.

import { readFileSync } from "node:fs";

const clamp01 = (x) => Math.min(1, Math.max(0, x));

function parseNumber(token, scale = 1) {
  const t = token.trim();
  if (t.endsWith("%")) return (parseFloat(t) / 100) * scale;
  return parseFloat(t);
}

function parseAlpha(token) {
  if (token === undefined) return 1;
  const t = token.trim();
  return clamp01(t.endsWith("%") ? parseFloat(t) / 100 : parseFloat(t));
}

function hslToRgb(h, s, l) {
  h = ((h % 360) + 360) % 360;
  const c = (1 - Math.abs(2 * l - 1)) * s;
  const x = c * (1 - Math.abs(((h / 60) % 2) - 1));
  const m = l - c / 2;
  const [r, g, b] =
    h < 60 ? [c, x, 0] : h < 120 ? [x, c, 0] : h < 180 ? [0, c, x] :
    h < 240 ? [0, x, c] : h < 300 ? [x, 0, c] : [c, 0, x];
  return [(r + m) * 255, (g + m) * 255, (b + m) * 255];
}

const encode = (v) => (v <= 0.0031308 ? 12.92 * v : 1.055 * Math.pow(v, 1 / 2.4) - 0.055);

function oklchToRgb(L, C, hDeg) {
  const h = (hDeg * Math.PI) / 180;
  const a = C * Math.cos(h), b = C * Math.sin(h);
  const l = Math.pow(L + 0.3963377774 * a + 0.2158037573 * b, 3);
  const m = Math.pow(L - 0.1055613458 * a - 0.0638541728 * b, 3);
  const s = Math.pow(L - 0.0894841775 * a - 1.291485548 * b, 3);
  const lin = [
    4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
    -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
    -0.0041960863 * l - 0.7034186147 * m + 1.707614701 * s,
  ];
  return lin.map((v) => encode(clamp01(v)) * 255);
}

export function parseColour(input) {
  const s = String(input).trim().toLowerCase();
  if (s === "white") return { r: 255, g: 255, b: 255, a: 1 };
  if (s === "black") return { r: 0, g: 0, b: 0, a: 1 };

  const hex = s.match(/^#([0-9a-f]{3,8})$/);
  if (hex && [3, 4, 6, 8].includes(hex[1].length)) {
    let h = hex[1];
    if (h.length <= 4) h = [...h].map((ch) => ch + ch).join("");
    const n = (i) => parseInt(h.slice(i, i + 2), 16);
    return { r: n(0), g: n(2), b: n(4), a: h.length === 8 ? n(6) / 255 : 1 };
  }

  const fn = s.match(/^(rgba?|hsla?|oklch)\((.*)\)$/);
  if (fn) {
    const [body, alphaPart] = fn[2].split("/");
    const parts = body.split(/[\s,]+/).filter(Boolean);
    let alpha = parseAlpha(alphaPart);
    if (alphaPart === undefined && parts.length === 4) alpha = parseAlpha(parts.pop());
    if (parts.length !== 3) throw new Error(`cannot parse colour: ${input}`);
    if (fn[1].startsWith("rgb")) {
      const [r, g, b] = parts.map((p) => parseNumber(p, 255));
      return { r, g, b, a: alpha };
    }
    if (fn[1].startsWith("hsl")) {
      const [r, g, b] = hslToRgb(parseFloat(parts[0]), parseNumber(parts[1], 1) / (parts[1].includes("%") ? 1 : 100),
        parseNumber(parts[2], 1) / (parts[2].includes("%") ? 1 : 100));
      return { r, g, b, a: alpha };
    }
    const L = parts[0].endsWith("%") ? parseFloat(parts[0]) / 100 : parseFloat(parts[0]);
    const C = parts[1].endsWith("%") ? (parseFloat(parts[1]) / 100) * 0.4 : parseFloat(parts[1]);
    const [r, g, b] = oklchToRgb(L, C, parseFloat(parts[2]));
    return { r, g, b, a: alpha };
  }
  throw new Error(`cannot parse colour: ${input}`);
}

const over = (top, bottom) => ({
  r: top.r * top.a + bottom.r * (1 - top.a),
  g: top.g * top.a + bottom.g * (1 - top.a),
  b: top.b * top.a + bottom.b * (1 - top.a),
  a: 1,
});

export function luminance({ r, g, b }) {
  const lin = [r, g, b].map((v) => {
    const c = clamp01(v / 255);
    return c <= 0.04045 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4);
  });
  return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2];
}

export function ratio(fg, bg) {
  const a = luminance(fg), b = luminance(bg);
  return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
}

const toHex = ({ r, g, b }) =>
  "#" + [r, g, b].map((v) => Math.round(Math.min(255, Math.max(0, v))).toString(16).padStart(2, "0")).join("");

// Move the foreground towards black or white until it reaches the target; return the smaller move.
function suggest(fg, bg, target) {
  const candidates = [];
  for (const end of [{ r: 0, g: 0, b: 0 }, { r: 255, g: 255, b: 255 }]) {
    if (ratio(end, bg) < target) continue;
    let lo = 0, hi = 1;
    for (let i = 0; i < 24; i++) {
      const mid = (lo + hi) / 2;
      const c = { r: fg.r + (end.r - fg.r) * mid, g: fg.g + (end.g - fg.g) * mid, b: fg.b + (end.b - fg.b) * mid };
      if (ratio(c, bg) >= target) hi = mid; else lo = mid;
    }
    // Rounding to 8-bit can land a hair under the target; nudge until the hex itself passes.
    for (let move = hi; move <= 1.0001; move += 0.004) {
      const t = Math.min(move, 1);
      const hex = toHex({ r: fg.r + (end.r - fg.r) * t, g: fg.g + (end.g - fg.g) * t, b: fg.b + (end.b - fg.b) * t });
      const achieved = ratio(parseColour(hex), bg);
      if (achieved >= target) { candidates.push({ move: t, hex, ratio: achieved }); break; }
    }
  }
  return candidates.sort((a, b) => a.move - b.move)[0] ?? null;
}

export function check(fgInput, bgInput, { base = "#fff", min = 4.5, wantSuggestion = false, label = "" } = {}) {
  const baseColour = parseColour(base);
  let bg = parseColour(bgInput);
  const notes = [];
  if (bg.a < 1) { bg = over(bg, baseColour); notes.push(`background composited over ${base}`); }
  let fg = parseColour(fgInput);
  if (fg.a < 1) { fg = over(fg, bg); notes.push("foreground composited over background"); }
  const value = ratio(fg, bg);
  // Truncate, never round up: 4.497 is a failure, not 4.5.
  const shown = Math.floor(value * 100) / 100;
  const result = {
    label, fg: fgInput, bg: bgInput, ratio: shown,
    normalText: value >= 4.5, largeText: value >= 3, nonText: value >= 3, enhanced: value >= 7,
    passes: value >= min, notes,
  };
  if (wantSuggestion && value < min) {
    const s = suggest(fg, bg, min);
    result.suggestion = s ? { fg: s.hex, ratio: Math.floor(s.ratio * 100) / 100 } : null;
  }
  return result;
}

function main(argv) {
  const opts = { min: 4.5, base: "#fff", json: false, wantSuggestion: false };
  const colours = [];
  let file = null;
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a === "--min") opts.min = parseFloat(argv[++i]);
    else if (a === "--base") opts.base = argv[++i];
    else if (a === "--file") file = argv[++i];
    else if (a === "--json") opts.json = true;
    else if (a === "--suggest") opts.wantSuggestion = true;
    else if (a === "--help" || a === "-h") { console.log(readFileSync(new URL(import.meta.url), "utf8").split("\n").slice(1, 15).map((l) => l.replace(/^\/\/ ?/, "")).join("\n")); return 0; }
    else colours.push(a);
  }
  if (!Number.isFinite(opts.min)) { console.error("--min needs a number"); return 2; }

  const pairs = [];
  if (file) {
    for (const raw of readFileSync(file, "utf8").split("\n")) {
      const line = raw.replace(/(^|\s)#\s.*$/, "").trim();   // "# comment"; a hex colour has no space after #
      if (!line) continue;
      const [fg, bg, label = ""] = line.split("|").map((p) => p.trim());
      if (!fg || !bg) { console.error(`skipped (need "fg | bg"): ${raw}`); continue; }
      pairs.push({ fg, bg, label });
    }
  }
  if (colours.length % 2 !== 0) { console.error("colours must come in foreground background pairs"); return 2; }
  for (let i = 0; i < colours.length; i += 2) pairs.push({ fg: colours[i], bg: colours[i + 1], label: "" });
  if (pairs.length === 0) { console.error('usage: node contrast.mjs "<fg>" "<bg>" [...] | --file pairs.txt  (see --help)'); return 2; }

  const results = [];
  for (const p of pairs) {
    try { results.push(check(p.fg, p.bg, { ...opts, label: p.label })); }
    catch (err) { console.error(err.message); return 2; }
  }

  if (opts.json) console.log(JSON.stringify(results, null, 2));
  else {
    const yes = (v) => (v ? "pass" : "FAIL");
    for (const r of results) {
      const name = r.label ? `${r.label}: ` : "";
      console.log(`${name}${r.fg} on ${r.bg}  ${r.ratio.toFixed(2)}:1  text ${yes(r.normalText)} (4.5)  large text ${yes(r.largeText)} (3)  icons/borders/focus ${yes(r.nonText)} (3)${r.enhanced ? "  AAA" : ""}`);
      for (const n of r.notes) console.log(`  note: ${n}`);
      if (r.suggestion) console.log(`  nearest foreground reaching ${opts.min}:1 is ${r.suggestion.fg} (${r.suggestion.ratio.toFixed(2)}:1)`);
      else if (r.suggestion === null) console.log(`  no foreground reaches ${opts.min}:1 on this background; change the background`);
    }
    const failed = results.filter((r) => !r.passes).length;
    console.log(`${results.length} pair(s), ${failed} below ${opts.min}:1`);
  }
  return results.some((r) => !r.passes) ? 1 : 0;
}

if (import.meta.url === `file://${process.argv[1]}` || process.argv[1]?.endsWith("contrast.mjs")) {
  process.exit(main(process.argv.slice(2)));
}
