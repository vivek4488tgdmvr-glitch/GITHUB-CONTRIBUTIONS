import {
  apcaContrast,
  apcaGrade,
  normalizeHex,
  relativeLuminance,
  simulateCvd,
  suggestAccessibleColor,
  wcagContrast,
  wcagGrade,
} from './src/color.js';
import { exportCss, exportCsv, exportJson } from './src/exporter.js';
import { PRESETS } from './src/presets.js';

const STORAGE_KEY = 'contrast-workbench:v1';

const state = {
  presetKey: 'editorial-print',
  swatches: structuredClone(PRESETS['editorial-print'].swatches),
  metric: 'wcag',
  cvd: 'none',
  dimSelf: true,
  selectedFg: 'ink',
  selectedBg: 'paper',
  exportTab: 'css',
  note: '',
};

const els = {
  presetSelect: document.getElementById('preset-select'),
  metricSelect: document.getElementById('metric-select'),
  cvdSelect: document.getElementById('cvd-select'),
  hideSelfToggle: document.getElementById('hide-self-toggle'),
  swatchList: document.getElementById('swatch-list'),
  addForm: document.getElementById('add-swatch-form'),
  newName: document.getElementById('new-name'),
  newHex: document.getElementById('new-hex'),
  formError: document.getElementById('form-error'),
  matrix: document.getElementById('contrast-matrix'),
  pairCount: document.getElementById('pair-count'),
  statAaa: document.getElementById('stat-aaa'),
  statAa: document.getElementById('stat-aa'),
  statAal: document.getElementById('stat-aal'),
  statFail: document.getElementById('stat-fail'),
  inspectorCaption: document.getElementById('inspector-caption'),
  specimen: document.getElementById('specimen'),
  specMeta: document.getElementById('spec-meta'),
  readoutWcag: document.getElementById('readout-wcag'),
  readoutWcagGrade: document.getElementById('readout-wcag-grade'),
  readoutApca: document.getElementById('readout-apca'),
  readoutApcaGrade: document.getElementById('readout-apca-grade'),
  fgDot: document.getElementById('fg-dot'),
  bgDot: document.getElementById('bg-dot'),
  fgReadout: document.getElementById('fg-readout'),
  bgReadout: document.getElementById('bg-readout'),
  autofixNote: document.getElementById('autofix-note'),
  swapBtn: document.getElementById('swap-pair-btn'),
  fixAaBtn: document.getElementById('fix-aa-btn'),
  fixAaaBtn: document.getElementById('fix-aaa-btn'),
  exportOutput: document.getElementById('export-output'),
  copyBtn: document.getElementById('copy-export-btn'),
  downloadBtn: document.getElementById('download-export-btn'),
};

function saveState() {
  try {
    localStorage.setItem(
      STORAGE_KEY,
      JSON.stringify({
        presetKey: state.presetKey,
        swatches: state.swatches,
        metric: state.metric,
        cvd: state.cvd,
        dimSelf: state.dimSelf,
        selectedFg: state.selectedFg,
        selectedBg: state.selectedBg,
      })
    );
  } catch {
    // Storage may be unavailable under private browsing rules.
  }
}

function loadState() {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return;
    const saved = JSON.parse(raw);
    if (Array.isArray(saved.swatches) && saved.swatches.length >= 2) {
      state.swatches = saved.swatches.filter(
        (s) => s && typeof s.id === 'string' && typeof s.name === 'string' && normalizeHex(s.hex)
      );
    }
    if (saved.presetKey && PRESETS[saved.presetKey]) state.presetKey = saved.presetKey;
    if (saved.metric === 'wcag' || saved.metric === 'apca') state.metric = saved.metric;
    if (['none', 'protanopia', 'deuteranopia', 'tritanopia'].includes(saved.cvd)) {
      state.cvd = saved.cvd;
    }
    if (typeof saved.dimSelf === 'boolean') state.dimSelf = saved.dimSelf;
    if (typeof saved.selectedFg === 'string') state.selectedFg = saved.selectedFg;
    if (typeof saved.selectedBg === 'string') state.selectedBg = saved.selectedBg;
  } catch {
    // Ignore malformed saved state.
  }
}

function ensureSelection() {
  const ids = new Set(state.swatches.map((s) => s.id));
  if (!ids.has(state.selectedFg)) state.selectedFg = state.swatches[0]?.id || '';
  if (!ids.has(state.selectedBg)) {
    state.selectedBg = state.swatches[1]?.id || state.swatches[0]?.id || '';
  }
}

function renderPresets() {
  els.presetSelect.innerHTML = '';
  for (const [key, preset] of Object.entries(PRESETS)) {
    const opt = document.createElement('option');
    opt.value = key;
    opt.textContent = preset.label;
    opt.selected = key === state.presetKey;
    els.presetSelect.appendChild(opt);
  }
}

function renderSwatches() {
  els.swatchList.innerHTML = '';
  for (const sw of state.swatches) {
    const row = document.createElement('div');
    row.className = 'swatch-row';

    const picker = document.createElement('input');
    picker.type = 'color';
    picker.value = sw.hex;
    picker.setAttribute('aria-label', `${sw.name} color picker`);
    picker.addEventListener('input', () => {
      sw.hex = picker.value.toLowerCase();
      hexInput.value = sw.hex;
      state.note = '';
      renderMatrix();
      renderSummary();
      renderInspector();
      renderExport();
      saveState();
    });

    const nameInput = document.createElement('input');
    nameInput.type = 'text';
    nameInput.className = 'swatch-name';
    nameInput.value = sw.name;
    nameInput.setAttribute('aria-label', `${sw.name} name`);
    nameInput.addEventListener('change', () => {
      sw.name = nameInput.value.trim() || 'Color';
      nameInput.value = sw.name;
      renderMatrix();
      renderInspector();
      renderExport();
      saveState();
    });

    const hexInput = document.createElement('input');
    hexInput.type = 'text';
    hexInput.className = 'swatch-hex';
    hexInput.value = sw.hex;
    hexInput.setAttribute('aria-label', `${sw.name} hex code`);
    hexInput.addEventListener('change', () => {
      const normalized = normalizeHex(hexInput.value);
      if (!normalized) {
        hexInput.value = sw.hex;
        els.formError.textContent = `Ignored invalid hex value for ${sw.name}.`;
        return;
      }
      els.formError.textContent = '';
      sw.hex = normalized;
      picker.value = normalized;
      hexInput.value = normalized;
      state.note = '';
      renderAll();
    });

    const removeBtn = document.createElement('button');
    removeBtn.type = 'button';
    removeBtn.className = 'icon-btn';
    removeBtn.textContent = '×';
    removeBtn.title = `Remove ${sw.name}`;
    removeBtn.disabled = state.swatches.length <= 2;
    removeBtn.addEventListener('click', () => {
      state.swatches = state.swatches.filter((item) => item.id !== sw.id);
      ensureSelection();
      state.note = '';
      renderAll();
    });

    const meta = document.createElement('div');
    meta.className = 'swatch-meta';
    meta.textContent = `L=${relativeLuminance(sw.hex).toFixed(3)}`;

    row.append(picker, nameInput, hexInput, removeBtn, meta);
    els.swatchList.appendChild(row);
  }
}

function renderSummary() {
  let total = 0;
  let aaa = 0;
  let aa = 0;
  let aal = 0;
  let fail = 0;

  for (const fg of state.swatches) {
    for (const bg of state.swatches) {
      if (fg.id === bg.id) continue;
      total += 1;
      const ratio = wcagContrast(fg.hex, bg.hex);
      if (ratio >= 7) aaa += 1;
      else if (ratio >= 4.5) aa += 1;
      else if (ratio >= 3) aal += 1;
      else fail += 1;
    }
  }

  els.pairCount.textContent = `${total} pairs`;
  els.statAaa.textContent = String(aaa);
  els.statAa.textContent = String(aa);
  els.statAal.textContent = String(aal);
  els.statFail.textContent = String(fail);
}

function renderMatrix() {
  const table = els.matrix;
  table.innerHTML = '';

  const thead = document.createElement('thead');
  const headRow = document.createElement('tr');
  const corner = document.createElement('th');
  corner.textContent = 'FG \\ BG';
  headRow.appendChild(corner);

  for (const bg of state.swatches) {
    const th = document.createElement('th');
    const dispHex = simulateCvd(bg.hex, state.cvd);
    th.innerHTML = `<span class="axis-token"><span class="swatch-dot" style="background:${dispHex}"></span><span></span></span>`;
    th.querySelector('span > span:last-child').textContent = bg.name;
    headRow.appendChild(th);
  }
  thead.appendChild(headRow);
  table.appendChild(thead);

  const tbody = document.createElement('tbody');
  for (const fg of state.swatches) {
    const tr = document.createElement('tr');
    const rowHead = document.createElement('th');
    const fgDisp = simulateCvd(fg.hex, state.cvd);
    rowHead.innerHTML = `<span class="axis-token"><span class="swatch-dot" style="background:${fgDisp}"></span><span></span></span>`;
    rowHead.querySelector('span > span:last-child').textContent = fg.name;
    tr.appendChild(rowHead);

    for (const bg of state.swatches) {
      const td = document.createElement('td');
      const bgDisp = simulateCvd(bg.hex, state.cvd);
      td.style.background = bgDisp;
      td.style.color = fgDisp;
      if (fg.id === bg.id && state.dimSelf) td.classList.add('is-self');
      if (fg.id === state.selectedFg && bg.id === state.selectedBg) {
        td.classList.add('is-selected');
      }

      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'matrix-cell';

      const sample = document.createElement('span');
      sample.className = 'cell-sample';
      sample.textContent = 'Aa';

      const score = document.createElement('span');
      score.className = 'cell-score';
      const grade = document.createElement('span');
      grade.className = 'cell-grade';

      if (state.metric === 'wcag') {
        const ratio = wcagContrast(fg.hex, bg.hex);
        score.textContent = `${ratio.toFixed(2)}:1`;
        grade.textContent = wcagGrade(ratio).code;
      } else {
        const lc = apcaContrast(fg.hex, bg.hex);
        score.textContent = `Lc ${lc.toFixed(0)}`;
        grade.textContent = apcaGrade(lc).code;
      }

      btn.setAttribute('aria-label', `${fg.name} on ${bg.name}: ${score.textContent}`);
      btn.addEventListener('click', () => {
        state.selectedFg = fg.id;
        state.selectedBg = bg.id;
        state.note = '';
        renderMatrix();
        renderInspector();
        saveState();
      });

      btn.append(sample, score, grade);
      td.appendChild(btn);
      tr.appendChild(td);
    }
    tbody.appendChild(tr);
  }
  table.appendChild(tbody);
}

function applyBadgeClass(el, level) {
  el.classList.remove('is-ok', 'is-warn', 'is-fail');
  el.classList.add(level);
}

function renderInspector() {
  const fg = state.swatches.find((s) => s.id === state.selectedFg);
  const bg = state.swatches.find((s) => s.id === state.selectedBg);
  if (!fg || !bg) return;

  const fgDisp = simulateCvd(fg.hex, state.cvd);
  const bgDisp = simulateCvd(bg.hex, state.cvd);
  const ratio = wcagContrast(fg.hex, bg.hex);
  const wg = wcagGrade(ratio);
  const lc = apcaContrast(fg.hex, bg.hex);
  const ag = apcaGrade(lc);

  els.specimen.style.color = fgDisp;
  els.specimen.style.background = bgDisp;
  els.specMeta.textContent =
    state.cvd === 'none'
      ? `${fg.name} on ${bg.name}`
      : `${fg.name} on ${bg.name} (${state.cvd} simulation)`;
  els.inspectorCaption.textContent = `Scores reflect true hex values. Preview uses ${
    state.cvd === 'none' ? 'standard' : state.cvd
  } vision.`;

  els.readoutWcag.textContent = `${ratio.toFixed(2)}:1`;
  els.readoutWcagGrade.textContent = wg.label;
  applyBadgeClass(
    els.readoutWcagGrade,
    ratio >= 4.5 ? 'is-ok' : ratio >= 3 ? 'is-warn' : 'is-fail'
  );

  els.readoutApca.textContent = `${lc >= 0 ? '+' : ''}${lc.toFixed(1)}`;
  els.readoutApcaGrade.textContent = ag.label;
  applyBadgeClass(
    els.readoutApcaGrade,
    Math.abs(lc) >= 60 ? 'is-ok' : Math.abs(lc) >= 45 ? 'is-warn' : 'is-fail'
  );

  els.fgDot.style.background = fgDisp;
  els.bgDot.style.background = bgDisp;
  els.fgReadout.textContent = fg.hex;
  els.bgReadout.textContent = bg.hex;
  els.autofixNote.textContent = state.note;
}

function getExportText() {
  if (state.exportTab === 'json') return exportJson(state.swatches);
  if (state.exportTab === 'csv') return exportCsv(state.swatches);
  return exportCss(state.swatches);
}

function renderExport() {
  els.exportOutput.textContent = getExportText();
}

function renderAll() {
  ensureSelection();
  els.metricSelect.value = state.metric;
  els.cvdSelect.value = state.cvd;
  els.hideSelfToggle.checked = state.dimSelf;
  renderPresets();
  renderSwatches();
  renderSummary();
  renderMatrix();
  renderInspector();
  renderExport();
  saveState();
}

function applyAutoFix(targetRatio, label) {
  const fg = state.swatches.find((s) => s.id === state.selectedFg);
  const bg = state.swatches.find((s) => s.id === state.selectedBg);
  if (!fg || !bg) return;
  if (fg.id === bg.id) {
    state.note = 'Pick two different colors before running auto-fix.';
    renderInspector();
    return;
  }
  const previous = fg.hex;
  const fixed = suggestAccessibleColor(fg.hex, bg.hex, targetRatio);
  if (fixed === previous) {
    state.note = `${fg.name} already meets ${label} on ${bg.name}.`;
    renderInspector();
    return;
  }
  fg.hex = fixed;
  const nextRatio = wcagContrast(fg.hex, bg.hex).toFixed(2);
  state.note = `Adjusted ${fg.name} from ${previous} to ${fixed} (${nextRatio}:1 on ${bg.name}).`;
  renderAll();
}

els.presetSelect.addEventListener('change', () => {
  const key = els.presetSelect.value;
  if (!PRESETS[key]) return;
  state.presetKey = key;
  state.swatches = structuredClone(PRESETS[key].swatches);
  state.selectedFg = state.swatches[2]?.id || state.swatches[0].id;
  state.selectedBg = state.swatches[0].id;
  state.note = `Loaded ${PRESETS[key].label} preset.`;
  renderAll();
});

els.metricSelect.addEventListener('change', () => {
  state.metric = els.metricSelect.value;
  renderMatrix();
  saveState();
});

els.cvdSelect.addEventListener('change', () => {
  state.cvd = els.cvdSelect.value;
  renderMatrix();
  renderInspector();
  saveState();
});

els.hideSelfToggle.addEventListener('change', () => {
  state.dimSelf = els.hideSelfToggle.checked;
  renderMatrix();
  saveState();
});

els.addForm.addEventListener('submit', (event) => {
  event.preventDefault();
  const name = els.newName.value.trim();
  const hex = normalizeHex(els.newHex.value);
  if (!name) {
    els.formError.textContent = 'Enter a token name.';
    return;
  }
  if (!hex) {
    els.formError.textContent = 'Use a valid 3- or 6-digit hex color.';
    return;
  }
  els.formError.textContent = '';
  const id = `c-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 6)}`;
  state.swatches.push({ id, name, hex });
  els.newName.value = '';
  state.selectedFg = id;
  state.note = `Added ${name} (${hex}).`;
  renderAll();
});

els.swapBtn.addEventListener('click', () => {
  [state.selectedFg, state.selectedBg] = [state.selectedBg, state.selectedFg];
  state.note = '';
  renderMatrix();
  renderInspector();
  saveState();
});

els.fixAaBtn.addEventListener('click', () => applyAutoFix(4.5, 'AA (4.5:1)'));
els.fixAaaBtn.addEventListener('click', () => applyAutoFix(7.0, 'AAA (7:1)'));

document.querySelectorAll('[data-export]').forEach((btn) => {
  btn.addEventListener('click', () => {
    state.exportTab = btn.dataset.export;
    document.querySelectorAll('[data-export]').forEach((other) => {
      other.classList.toggle('is-active', other === btn);
    });
    renderExport();
  });
});

els.copyBtn.addEventListener('click', async () => {
  try {
    await navigator.clipboard.writeText(getExportText());
    const old = els.copyBtn.textContent;
    els.copyBtn.textContent = 'Copied';
    setTimeout(() => {
      els.copyBtn.textContent = old;
    }, 1200);
  } catch {
    state.note = 'Clipboard access denied by browser.';
    renderInspector();
  }
});

els.downloadBtn.addEventListener('click', () => {
  const ext = state.exportTab === 'json' ? 'json' : state.exportTab === 'csv' ? 'csv' : 'css';
  const blob = new Blob([getExportText()], { type: 'text/plain;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = `palette-contrast.${ext}`;
  a.click();
  URL.revokeObjectURL(url);
});

loadState();
renderAll();
