// Pure color conversion, WCAG 2.1 contrast, APCA (0.0.98G-4g),
// and CVD simulation helpers shared between browser UI and Node tests.

export function normalizeHex(input) {
  if (typeof input !== 'string') return null;
  const cleaned = input.trim().replace(/^#/, '');
  if (/^[0-9a-fA-F]{3}$/.test(cleaned)) {
    const expanded = cleaned
      .split('')
      .map((ch) => ch + ch)
      .join('');
    return `#${expanded.toLowerCase()}`;
  }
  if (/^[0-9a-fA-F]{6}$/.test(cleaned)) {
    return `#${cleaned.toLowerCase()}`;
  }
  return null;
}

export function hexToRgb(hex) {
  const norm = normalizeHex(hex);
  if (!norm) throw new Error(`Invalid hex color: ${hex}`);
  return {
    r: parseInt(norm.slice(1, 3), 16),
    g: parseInt(norm.slice(3, 5), 16),
    b: parseInt(norm.slice(5, 7), 16),
  };
}

export function rgbToHex({ r, g, b }) {
  const clamp = (n) => Math.max(0, Math.min(255, Math.round(n)));
  const part = (n) => clamp(n).toString(16).padStart(2, '0');
  return `#${part(r)}${part(g)}${part(b)}`;
}

export function rgbToHsl({ r, g, b }) {
  const rn = r / 255;
  const gn = g / 255;
  const bn = b / 255;
  const max = Math.max(rn, gn, bn);
  const min = Math.min(rn, gn, bn);
  const d = max - min;
  const l = (max + min) / 2;
  let h = 0;
  let s = 0;

  if (d !== 0) {
    s = l > 0.5 ? d / (2 - max - min) : d / (max + min);
    switch (max) {
      case rn:
        h = (gn - bn) / d + (gn < bn ? 6 : 0);
        break;
      case gn:
        h = (bn - rn) / d + 2;
        break;
      default:
        h = (rn - gn) / d + 4;
        break;
    }
    h *= 60;
  }

  return { h, s, l };
}

export function hslToRgb({ h, s, l }) {
  const hn = ((h % 360) + 360) % 360;
  const c = (1 - Math.abs(2 * l - 1)) * s;
  const x = c * (1 - Math.abs(((hn / 60) % 2) - 1));
  const m = l - c / 2;
  let rp = 0;
  let gp = 0;
  let bp = 0;

  if (hn < 60) [rp, gp, bp] = [c, x, 0];
  else if (hn < 120) [rp, gp, bp] = [x, c, 0];
  else if (hn < 180) [rp, gp, bp] = [0, c, x];
  else if (hn < 240) [rp, gp, bp] = [0, x, c];
  else if (hn < 300) [rp, gp, bp] = [x, 0, c];
  else [rp, gp, bp] = [c, 0, x];

  return {
    r: Math.round((rp + m) * 255),
    g: Math.round((gp + m) * 255),
    b: Math.round((bp + m) * 255),
  };
}

function linearizeChannel(channel255) {
  const c = channel255 / 255;
  return c <= 0.04045 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4);
}

export function relativeLuminance(hex) {
  const { r, g, b } = hexToRgb(hex);
  return (
    0.2126 * linearizeChannel(r) +
    0.7152 * linearizeChannel(g) +
    0.0722 * linearizeChannel(b)
  );
}

export function wcagContrast(fgHex, bgHex) {
  const l1 = relativeLuminance(fgHex);
  const l2 = relativeLuminance(bgHex);
  const lighter = Math.max(l1, l2);
  const darker = Math.min(l1, l2);
  return (lighter + 0.05) / (darker + 0.05);
}

export function wcagGrade(ratio) {
  if (ratio >= 7) return { code: 'AAA', label: 'AAA (7:1+)' };
  if (ratio >= 4.5) return { code: 'AA', label: 'AA (4.5:1+)' };
  if (ratio >= 3) return { code: 'AA-L', label: 'AA Large (3:1+)' };
  return { code: 'FAIL', label: 'Fail (<3:1)' };
}

// APCA-W3 0.0.98G-4g contrast (returns signed Lc: positive for dark-on-light,
// negative for light-on-dark).
export function apcaContrast(fgHex, bgHex) {
  const fg = hexToRgb(fgHex);
  const bg = hexToRgb(bgHex);

  const mainTRC = 2.4;
  const sRco = 0.2126729;
  const sGco = 0.7151522;
  const sBco = 0.072175;
  const blkThrs = 0.022;
  const blkClmp = 1.414;
  const deltaYmin = 0.0005;
  const scaleBoW = 1.14;
  const scaleWoB = 1.14;
  const loBoWoffset = 0.027;
  const loWoBoffset = 0.027;
  const loClip = 0.1;

  const yFromRgb = ({ r, g, b }) =>
    sRco * Math.pow(r / 255, mainTRC) +
    sGco * Math.pow(g / 255, mainTRC) +
    sBco * Math.pow(b / 255, mainTRC);

  let txtY = yFromRgb(fg);
  let bgY = yFromRgb(bg);

  txtY = txtY > blkThrs ? txtY : txtY + Math.pow(blkThrs - txtY, blkClmp);
  bgY = bgY > blkThrs ? bgY : bgY + Math.pow(blkThrs - bgY, blkClmp);

  if (Math.abs(bgY - txtY) < deltaYmin) return 0;

  let sapc = 0;
  let output = 0;
  if (bgY > txtY) {
    sapc = (Math.pow(bgY, 0.56) - Math.pow(txtY, 0.57)) * scaleBoW;
    output = sapc < loClip ? 0 : sapc - loBoWoffset;
  } else {
    sapc = (Math.pow(bgY, 0.65) - Math.pow(txtY, 0.62)) * scaleWoB;
    output = sapc > -loClip ? 0 : sapc + loWoBoffset;
  }
  return output * 100;
}

export function apcaGrade(lc) {
  const abs = Math.abs(lc);
  if (abs >= 90) return { code: 'L90', label: 'Body (preferred)' };
  if (abs >= 75) return { code: 'L75', label: 'Body text' };
  if (abs >= 60) return { code: 'L60', label: 'Readable UI' };
  if (abs >= 45) return { code: 'L45', label: 'Large text' };
  if (abs >= 30) return { code: 'L30', label: 'Placeholder / icon' };
  return { code: 'FAIL', label: 'Low contrast' };
}

// Adjust only HSL lightness to meet `targetRatio` against `bgHex`, choosing
// whichever direction (darker or lighter) requires the smallest shift.
export function suggestAccessibleColor(fgHex, bgHex, targetRatio = 4.5) {
  const current = wcagContrast(fgHex, bgHex);
  if (current >= targetRatio) return normalizeHex(fgHex);

  const hsl = rgbToHsl(hexToRgb(fgHex));

  const search = (towardDark) => {
    let lo = towardDark ? 0 : hsl.l;
    let hi = towardDark ? hsl.l : 1;
    let best = null;
    for (let i = 0; i < 24; i++) {
      const mid = (lo + hi) / 2;
      const candidate = rgbToHex(hslToRgb({ h: hsl.h, s: hsl.s, l: mid }));
      const ratio = wcagContrast(candidate, bgHex);
      if (ratio >= targetRatio) {
        best = { hex: candidate, dist: Math.abs(mid - hsl.l), ratio };
        if (towardDark) lo = mid;
        else hi = mid;
      } else {
        if (towardDark) hi = mid;
        else lo = mid;
      }
    }
    return best;
  };

  const darker = search(true);
  const lighter = search(false);
  if (darker && lighter) return darker.dist <= lighter.dist ? darker.hex : lighter.hex;
  if (darker) return darker.hex;
  if (lighter) return lighter.hex;
  return relativeLuminance(bgHex) > 0.5 ? '#000000' : '#ffffff';
}

// Approximate Machado/Brettel-inspired sRGB linear projection matrices for CVD preview.
const CVD_MATRICES = {
  protanopia: [
    [0.567, 0.433, 0.0],
    [0.558, 0.442, 0.0],
    [0.0, 0.242, 0.758],
  ],
  deuteranopia: [
    [0.625, 0.375, 0.0],
    [0.7, 0.3, 0.0],
    [0.0, 0.3, 0.7],
  ],
  tritanopia: [
    [0.95, 0.05, 0.0],
    [0.0, 0.433, 0.567],
    [0.0, 0.475, 0.525],
  ],
};

export function simulateCvd(hex, mode) {
  if (!mode || mode === 'none' || !CVD_MATRICES[mode]) return normalizeHex(hex);
  const { r, g, b } = hexToRgb(hex);
  const m = CVD_MATRICES[mode];
  return rgbToHex({
    r: r * m[0][0] + g * m[0][1] + b * m[0][2],
    g: r * m[1][0] + g * m[1][1] + b * m[1][2],
    b: r * m[2][0] + g * m[2][1] + b * m[2][2],
  });
}

export function slugifyToken(name) {
  const slug = String(name || 'color')
    .toLowerCase()
    .trim()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '');
  return slug || 'color';
}
