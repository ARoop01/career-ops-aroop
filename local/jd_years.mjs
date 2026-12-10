#!/usr/bin/env node
// Reads data/jd-text.jsonl and runs the scanner's own years-of-experience parser
// (jd-years.mjs) on every saved JD. Writes data/jd-years.json: {url: {min, display, quote}}.
// local/daily_report.py drops jobs whose JD asks for more than 2 years.
import { readFileSync, writeFileSync, existsSync } from 'fs';
import path from 'path';
import { fileURLToPath } from 'url';
import { parseYearsRequirement } from '../jd-years.mjs';

const root = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const src = path.join(root, 'data/jd-text.jsonl');
const out = {};
if (existsSync(src)) {
  for (const line of readFileSync(src, 'utf-8').split('\n')) {
    let r; try { r = JSON.parse(line); } catch { continue; }
    if (!r.text) continue;
    const req = parseYearsRequirement(r.text);
    if (req.status !== 'stated' || req.min == null) continue;
    const quote = (req.mentions.find(m => m.floor === req.min) || req.mentions[0] || {}).quote || '';
    out[r.url] = { min: req.min, display: req.display, confident: !!req.confident, quote: quote.slice(0, 200) };
  }
}
writeFileSync(path.join(root, 'data/jd-years.json'), JSON.stringify(out));
const over = Object.values(out).filter(v => v.min > 2).length;
console.log(`jd years: ${Object.keys(out).length} JDs state a requirement, ${over} ask more than 2 years`);
