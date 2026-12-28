import assert from 'node:assert/strict';
import test from 'node:test';

import {
  apcaContrast,
  hexToRgb,
  normalizeHex,
  relativeLuminance,
  simulateCvd,
  suggestAccessibleColor,
  wcagContrast,
  wcagGrade,
} from '../src/color.js';
import { exportCss, exportCsv, exportJson } from '../src/exporter.js';
import { PRESETS } from '../src/presets.js';

test('normalizeHex handles 3-digit, 6-digit, and invalid values', () => {
  assert.equal(normalizeHex('#ABC'), '#aabbcc');
  assert.equal(normalizeHex('1e1c1a'), '#1e1c1a');
  assert.equal(normalizeHex('#12345'), null);
  assert.equal(normalizeHex('not-a-hex'), null);
});

test('relative luminance and WCAG contrast match reference values', () => {
  assert.equal(relativeLuminance('#000000'), 0);
  assert.equal(relativeLuminance('#ffffff'), 1);
  assert.equal(wcagContrast('#000000', '#ffffff'), 21);
  assert.equal(wcagContrast('#8c3b2b', '#8c3b2b'), 1);

  const editorial = wcagContrast('#1e1c1a', '#f6f3ee');
  assert.ok(editorial > 14, `expected > 14:1, got ${editorial}`);
  assert.equal(wcagGrade(editorial).code, 'AAA');
  assert.equal(wcagGrade(4.6).code, 'AA');
  assert.equal(wcagGrade(3.2).code, 'AA-L');
  assert.equal(wcagGrade(2.1).code, 'FAIL');
});

test('APCA reports opposite polarity for dark-on-light vs light-on-dark', () => {
  const darkOnLight = apcaContrast('#1e1c1a', '#f6f3ee');
  const lightOnDark = apcaContrast('#dfd9c8', '#1b1b18');
  assert.ok(darkOnLight > 80, `expected positive Lc > 80, got ${darkOnLight}`);
  assert.ok(lightOnDark < -70, `expected negative Lc < -70, got ${lightOnDark}`);
  assert.equal(apcaContrast('#888888', '#888888'), 0);
});

test('suggestAccessibleColor preserves passing colors and fixes failing ones', () => {
  assert.equal(suggestAccessibleColor('#1e1c1a', '#f6f3ee', 4.5), '#1e1c1a');

  const failing = '#b0a99f';
  const bg = '#f6f3ee';
  assert.ok(wcagContrast(failing, bg) < 4.5);

  const fixedAa = suggestAccessibleColor(failing, bg, 4.5);
  assert.ok(wcagContrast(fixedAa, bg) >= 4.5);

  const fixedAaa = suggestAccessibleColor(failing, bg, 7.0);
  assert.ok(wcagContrast(fixedAaa, bg) >= 7.0);
});

test('simulateCvd leaves colors unchanged for standard vision and shifts protanopia', () => {
  assert.equal(simulateCvd('#8c3b2b', 'none'), '#8c3b2b');
  const sim = simulateCvd('#8c3b2b', 'protanopia');
  assert.match(sim, /^#[0-9a-f]{6}$/);
  assert.notEqual(sim, '#8c3b2b');
  assert.deepEqual(hexToRgb('#000000'), { r: 0, g: 0, b: 0 });
});

test('exporters output valid CSS variables, JSON tokens, and CSV matrix', () => {
  const swatches = PRESETS['editorial-print'].swatches;
  const css = exportCss(swatches);
  assert.match(css, /:root \{/);
  assert.match(css, /--color-paper: #f6f3ee;/);

  const parsed = JSON.parse(exportJson(swatches));
  assert.equal(parsed.tokens.oxblood.$value, '#8c3b2b');
  assert.equal(parsed.contrastPairs.length, swatches.length * (swatches.length - 1));

  const csv = exportCsv(swatches);
  const lines = csv.trim().split('\n');
  assert.equal(lines.length, swatches.length + 1);
});
