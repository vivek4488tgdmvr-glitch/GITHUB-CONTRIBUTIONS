// Export generators for CSS custom properties, JSON tokens, and CSV contrast matrix.

import { apcaContrast, relativeLuminance, slugifyToken, wcagContrast, wcagGrade } from './color.js';

export function exportCss(swatches, prefix = 'color') {
  const lines = [':root {'];
  const seen = new Map();
  for (const sw of swatches) {
    let key = slugifyToken(sw.name);
    const count = (seen.get(key) || 0) + 1;
    seen.set(key, count);
    if (count > 1) key = `${key}-${count}`;
    const lum = relativeLuminance(sw.hex).toFixed(3);
    lines.push(`  --${prefix}-${key}: ${sw.hex}; /* L=${lum} */`);
  }
  lines.push('}');
  return lines.join('\n');
}

export function exportJson(swatches) {
  const tokens = {};
  const seen = new Map();
  for (const sw of swatches) {
    let key = slugifyToken(sw.name);
    const count = (seen.get(key) || 0) + 1;
    seen.set(key, count);
    if (count > 1) key = `${key}-${count}`;
    tokens[key] = {
      $value: sw.hex,
      $type: 'color',
      luminance: Number(relativeLuminance(sw.hex).toFixed(4)),
    };
  }
  const pairs = [];
  for (const fg of swatches) {
    for (const bg of swatches) {
      if (fg.id === bg.id) continue;
      const ratio = Number(wcagContrast(fg.hex, bg.hex).toFixed(2));
      const lc = Number(apcaContrast(fg.hex, bg.hex).toFixed(1));
      pairs.push({
        fg: fg.name,
        bg: bg.name,
        wcag: ratio,
        grade: wcagGrade(ratio).code,
        apcaLc: lc,
      });
    }
  }
  return JSON.stringify({ tokens, contrastPairs: pairs }, null, 2);
}

export function exportCsv(swatches) {
  const escape = (val) => {
    const s = String(val);
    return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
  };
  const header = ['fg \\ bg', ...swatches.map((s) => escape(`${s.name} (${s.hex})`))];
  const rows = [header.join(',')];
  for (const fg of swatches) {
    const row = [escape(`${fg.name} (${fg.hex})`)];
    for (const bg of swatches) {
      row.push(wcagContrast(fg.hex, bg.hex).toFixed(2));
    }
    rows.push(row.join(','));
  }
  return rows.join('\n');
}
