# 002-color-contrast-workbench

A browser-based accessible palette builder and contrast matrix generator built with plain HTML, CSS, and ES modules using the **Editorial Print** palette (`#f6f3ee` paper, `#1e1c1a` ink, `#8c3b2b` oxblood accent).

## Features

- Editable palette tokens with hex validation, native color pickers, live relative luminance, and `localStorage` persistence
- Six grounded presets matching the repository style guide (Editorial Print, Drafting Vellum, Industrial Hardware, Archival Library, Matte Terminal, Field Notes)
- Full `N x N` foreground/background matrix with toggleable **WCAG 2.1 ratio** and **APCA Lc (0.0.98G-4g)** scoring
- Live typographic pair inspector with foreground/background swap and nearest-lightness **Auto-Fix** to AA (`4.5:1`) or AAA (`7:1`)
- Protanopia, deuteranopia, and tritanopia vision simulation on both the matrix and live specimen
- Export to CSS custom properties, W3C-style JSON tokens with contrast pairs, and CSV matrix

## Running Locally

Because ES modules load over HTTP rather than `file://`, serve the directory locally:

```powershell
cd projects/002-color-contrast-workbench
python -m http.server 8080
```

Then open `http://localhost:8080`.

## Running Tests

Core math and exporter modules have zero DOM dependencies and run under Node's built-in test runner:

```powershell
cd projects/002-color-contrast-workbench
node --test tests/color.test.mjs
```

## Notes on Formulas

- WCAG 2.1 uses the exact sRGB linearization threshold (`0.04045`) and `(L1 + 0.05) / (L2 + 0.05)`.
- APCA uses the `0.0.98G-4g` constants and reports signed `Lc` (positive for dark text on light ground, negative for light text on dark ground).
- Auto-fix searches HSL lightness in both directions and selects the smaller lightness delta that meets the target ratio while leaving hue and saturation intact.
