# Style Guide

Every project in this repository should read and look like it was built deliberately by an engineer and designer, not generated from a template.

## Visual Rules (UI & Canvas Projects)

### Banned defaults
- No purple, violet, indigo, or magenta-to-cyan gradients.
- No `#0f172a` / `#0a0e1a` navy-black dashboards with neon accents or glowing borders.
- No glassmorphism (`backdrop-filter: blur`) cards or floating translucent blobs.
- No heavy drop shadows, neon glows, or gradient text headings.
- No marketing hero banners, fake testimonials, emoji-filled headers, or hype copy ("Supercharge", "Next-gen", "Revolutionary", "AI-powered").

### Rotating palettes
Pick one palette per project and avoid repeating the previous project's palette:

1. **Editorial Print**
   - Paper: `#f6f3ee` | Surface: `#ffffff` | Ink: `#1e1c1a` | Muted: `#5f5a52` | Rule: `#d8d0c5` | Accent: `#8c3b2b` (oxblood)
2. **Drafting Vellum**
   - Canvas: `#eef1f3` | Surface: `#f9fafb` | Ink: `#1d2b36` | Muted: `#4d606e` | Rule: `#c2cbd2` | Accent: `#2c5d63` (pine slate)
3. **Industrial Hardware**
   - Base: `#e6e4df` | Panel: `#f2f0ec` | Ink: `#202124` | Muted: `#55575c` | Rule: `#c5c1b8` | Accent: `#c45a1e` (burnt ochre) | Secondary: `#3c4f3d` (olive)
4. **Archival Library**
   - Ground: `#faf8f2` | Surface: `#f2ede2` | Ink: `#26231f` | Muted: `#645b4e` | Rule: `#d6cebe` | Accent: `#2c4251` (Prussian blue)
5. **Matte Terminal**
   - Ground: `#1b1b18` | Panel: `#242420` | Ink: `#dfd9c8` | Muted: `#9a9586` | Rule: `#3b3a33` | Accent: `#8ea378` (sage) | Highlight: `#c29b4b` (amber)
6. **Field Notes**
   - Ground: `#f3f1ea` | Surface: `#fbfaf6` | Ink: `#232924` | Muted: `#596158` | Rule: `#d1cec3` | Accent: `#4a5d47` (moss) | Highlight: `#9a6c3e` (sienna)

### Layout & typography
- Prefer crisp 1px borders, generous whitespace, and clear grid alignment over nested shadow boxes.
- Use tabular numerals (`font-variant-numeric: tabular-nums`) for counters, metrics, clocks, and tables.
- Pair readable system/editorial fonts (`Georgia`, `'Segoe UI'`, `'Helvetica Neue'`, `system-ui`) with clean monospace (`'Cascadia Code'`, `'Consolas'`, `ui-monospace`) for code, IDs, and data.
- Keep copy terse and concrete. Labels name the control; status messages state the fact.

## Engineering & Git Rules

- **Atomic commits**: Aim for 8 to 15 genuine commits per daily project (scaffold, core module, secondary module, edge cases, CLI/UI wiring, tests, docs, polish/fix). Never make empty, whitespace-only, or artificial padding commits.
- **Commit format**: `<type>(<project>): <concise lowercase summary>`
  - Examples: `feat(001-mini-kv): add append-only write-ahead log`, `test(001-mini-kv): verify crash recovery after partial write`
- **Comments**: Explain *why* a non-obvious decision or invariant exists, not what the next line does.
- **Verification**: Run unit tests (`python -m unittest` / `node --test`) or a real smoke check before committing the final state of a project.
- **Docs**: Keep each project `README.md` short and factual: what it does, how to run it, architecture notes, and known limits.
