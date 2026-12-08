---
name: papercut
description: "Audit LaTeX manuscripts and compiled PDFs before conference or arXiv submission for page-budget overruns, broken references, BibTeX typos, margin hacks, Type 3 or unembedded fonts, nearly empty overflow pages, double-blind identity leaks, and dirty submission bundles. Use when preparing NeurIPS, ICML, ACL, IEEE, or arXiv camera-ready submissions, or running /papercut."
---

# Paper Cuts (`/papercut`)

*Rejected by a PDF? Not today.*

Paper Cuts acts like a grumpy conference program chair with a red pen. It checks your LaTeX tree, `.bib`/`.bbl`, `.log`/`.aux`, and binary `.pdf` before you hit submit on NeurIPS, ICML, ACL, IEEE, or arXiv.

## Short Command and Host Syntax

- **Terminal CLI**: `papercut --help` (or `python <skill-dir>/scripts/papercut.py --help`)
- **Antigravity**: `/papercut`
- **Claude**: `/paper-cuts:papercut`
- **ChatGPT / Codex**: Mention `Paper Cuts` or `$papercut` with the paper folder, `.tex`, or `.pdf` path

## Four-Stage Preflight Workflow

### 1. Run Full Triage (`preflight`)
Point `papercut` at your paper folder (or pass `--tex` and `--pdf` explicitly) with your target `--venue`:

```shell
python <skill-dir>/scripts/papercut.py preflight <paper-dir> --venue neurips-2026 --verbose
```

When `--venue` is omitted, Paper Cuts uses `generic-latex` and marks venue-specific rules (page cap, paper size, double-blind) as `UNKNOWN` instead of guessing. Export a single-file offline dark-mode **Camera-Ready Preflight Dossier** anytime:

```shell
python <skill-dir>/scripts/papercut.py preflight <paper-dir> --venue neurips-2026 --format html --output dossier.html
```

Consult `references/venue-policy-schema.md` for dated venue rules (`2026-12-08`) and the 5-state taxonomy (`PASS`, `FAIL`, `WARNING`, `NOT_RUN`, `UNKNOWN`).

### 2. Inspect Focused Subsystems (`pages`, `refs`, `layout`, `blind`)
Run narrow checks when iterating on one category:

```shell
python <skill-dir>/scripts/papercut.py pages submission.pdf --venue acl-2026
python <skill-dir>/scripts/papercut.py refs main.tex --bib refs.bib --log main.log
python <skill-dir>/scripts/papercut.py layout main.tex --pdf submission.pdf --venue ieee-conf
python <skill-dir>/scripts/papercut.py blind <paper-dir> --venue icml-2026
```

### 3. Preview Non-Destructive Fixes (`fix`)
Inspect suggested diffs for BibTeX citation typos and PDF metadata sanitization (`\pdfinfo`) without touching scientific prose, margins, or authorship blocks:

```shell
python <skill-dir>/scripts/papercut.py fix <paper-dir> --venue neurips-2026
```

Paper Cuts never auto-deletes `\author`, `\thanks`, or prose, and never suggests negative `\vspace` or margin shrinks.

### 4. Package a Clean Allowlisted ZIP (`bundle`)
Create a submission archive containing only resolved `.tex`, `.bib`, `.bbl`, `.sty`/`.cls`, and referenced figures while excluding `.git`, `.aux`, `.log`, and unused drafts:

```shell
python <skill-dir>/scripts/papercut.py bundle main.tex --bundle-out submission_clean.zip --dry-run
python <skill-dir>/scripts/papercut.py bundle main.tex --bundle-out submission_clean.zip
```

## Offline Demo

Run the bundled deadline-panic triage fixture with zero setup:

```shell
python <skill-dir>/scripts/papercut.py demo --verbose
```

Consult `references/worked-example.md` for a full before-and-after walkthrough.
