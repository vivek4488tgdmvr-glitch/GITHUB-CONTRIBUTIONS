# Engineering Lab

A daily log of small, self-contained software projects built to hold up under real inspection: interactive web tools, Python systems, command-line utilities, and visual simulations.

Each project lives in its own directory under `projects/` with source code, tests where applicable, and a short note explaining how it works and how to run it.

## Tracks

- **Web Tools** — Browser-based utilities and interfaces built with clean, grounded typography and restrained palettes (see [STYLE_GUIDE.md](STYLE_GUIDE.md)).
- **Systems & Algorithms** — Interpreters, storage engines, graph solvers, schedulers, and parsers written in Python 3.12+.
- **CLI Utilities** — Practical command-line tools for inspecting logs, files, diffs, SQLite databases, and codebases.
- **Simulations & Canvas** — Interactive math, physics, signal, and layout simulations rendered on HTML5 Canvas.

## Index

| Day | Project | Track | Stack | Status |
| --- | --- | --- | --- | --- |
| 1 | [001-mini-kv-engine](projects/001-mini-kv-engine/) | Systems | Python 3.12 (stdlib) | Complete (13 tests passing) |
| 2 | [002-color-contrast-workbench](projects/002-color-contrast-workbench/) | Web Tool | HTML/CSS/JS (ES modules) | Complete (6 tests passing) |
| 3 | [003-log-query-cli](projects/003-log-query-cli/) | CLI | Python 3.12 (stdlib) | Complete (34 tests passing) |

## Conventions

- Every change lands as small, focused commits (one module, feature, test pass, or fix per commit).
- Every project must run locally with clear instructions in its own `README.md`.
- Visual projects follow [STYLE_GUIDE.md](STYLE_GUIDE.md) and rotate through distinct human-crafted palettes.
- Project queue and completion status are tracked in [ROADMAP.md](ROADMAP.md).
