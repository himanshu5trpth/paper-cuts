<div align="center">

<img src="assets/logo.png" alt="Paper Cuts logo" width="220" />

# Paper Cuts

*Rejected by a PDF? Not today.*

[![MIT license](https://img.shields.io/badge/license-MIT-287c65)](LICENSE) [![Version 0.1.0](https://img.shields.io/badge/version-0.1.0-4268b2)](#status) [![Platforms](https://img.shields.io/badge/platforms-ChatGPT%20%7C%20Codex%20%7C%20Claude%20%7C%20Antigravity-6957a0)](#platform-packages) [![CI workflow](https://img.shields.io/badge/CI-unittest-3b82f6)](.github/workflows/ci.yml)

</div>

Paper Cuts (`papercut` / `/papercut`) runs mechanical preflight triage on LaTeX sources and compiled PDFs before submission. It walks your `.tex` tree, `.bib`/`.bbl`, `.aux`, `.log`, and binary `.pdf` to catch page-budget overruns, `??` markers, BibTeX typos, negative `\vspace` margin hacks, overfull `\hbox` overflows, Type 3 or unembedded fonts, double-blind identity leaks, and dirty `.zip` archives.

## Why it matters and who benefits

Submission portals reject manuscripts at 11:58 PM for mechanical errors that never appear in a quick PDF viewer glance. One unembedded font fails IEEE PDF eXpress, one `/Author` metadata field breaks double-blind anonymization, and one 3-line overflow onto page 10 triggers a desk reject.

- **Conference authors** check manuscripts against dated rules for `neurips-2026`, `icml-2026`, `acl-2026`, `ieee-conf`, and `arxiv-source`, with every check returning `PASS`, `FAIL`, `WARNING`, `NOT_RUN`, or `UNKNOWN`.
- **Students and research labs** inspect non-destructive `papercut fix` diffs for citation typos and `\pdfinfo` metadata stripping without altering prose or squeezing margins.
- **Maintainers and CI pipelines** gate releases with `--fail-on-error`, JSON reports, clean allowlisted `.zip` bundles (`--dry-run`), and a single-file offline dark-mode HTML **Camera-Ready Preflight Dossier**.

Preflight checks catch technical formatting, citation, PDF, and anonymization hazards. They never guarantee editorial or peer-review acceptance.

## How it works

![Paper Cuts quick overview](assets/overview.png)

## See it run

![Paper Cuts terminal and HTML Dossier walkthrough](assets/demo.gif)

[Read the full recorded command transcript](assets/demo-transcript.txt)

## Platform packages

| Platform | Skill location | Invocation |
| --- | --- | --- |
| Claude | `skills/papercut/SKILL.md` with `.claude-plugin/plugin.json` | `/paper-cuts:papercut` where plugin skills are supported |
| Antigravity | `skills/papercut/SKILL.md` with `plugin.json` | `/papercut` where skill slash commands are supported |
| ChatGPT / Codex | `skills/paper-cuts/SKILL.md` with `plugin.json` | Mention `Paper Cuts` or `$papercut` with the paper folder, `.tex`, or `.pdf` path |
| GitHub / CLI | `paper-cuts/SKILL.md` with runtime, launchers, and tests | Run `papercut --help` locally or load the skill in a compatible host |

The core runtime needs Python 3.10 or newer and zero third-party packages. When `pypdf`, `fitz`, `pdfinfo`, or `pdffonts` are installed on the machine, Paper Cuts uses them to cross-check the pure-Python binary PDF inspector.

## Install from GitHub or direct download

One repository works for **Claude**, **Antigravity**, **ChatGPT / Codex**, and local CLI use.

```shell
# Claude (run inside Claude)
/plugin marketplace add himanshu5trpth/paper-cuts
/plugin install paper-cuts@paper-cuts-marketplace

# Antigravity (Windows PowerShell)
git clone https://github.com/himanshu5trpth/paper-cuts.git "$HOME\.gemini\config\plugins\paper-cuts"

# Antigravity (macOS / Linux)
git clone https://github.com/himanshu5trpth/paper-cuts.git ~/.gemini/config/plugins/paper-cuts

# ChatGPT / Codex (Windows PowerShell)
git clone https://github.com/himanshu5trpth/paper-cuts.git "$HOME\.codex\skills\paper-cuts"

# Local CLI install via pip (zero-dependency core)
git clone https://github.com/himanshu5trpth/paper-cuts.git
cd paper-cuts
python -m pip install .
papercut --help

# Direct ZIP download
curl -L -o paper-cuts.zip https://github.com/himanshu5trpth/paper-cuts/archive/refs/heads/main.zip
```

After extracting the ZIP archive, run `python paper-cuts/scripts/papercut.py --help` or add the folder to `PATH` to invoke `papercut.cmd` on Windows and `sh ./papercut` on macOS or Linux. Copy the portable skill into any repository workspace with `papercut install-host antigravity --workspace /path/to/project` (or `claude`, `codex`, `cursor`).

## Quick start

Run the bundled offline demo against `examples/deadline-panic-paper/` first:

```shell
papercut --help
papercut --version
papercut demo --verbose
papercut venues
papercut preflight examples/deadline-panic-paper --venue neurips-2026 --format html --output dossier.html
papercut fix examples/deadline-panic-paper --venue neurips-2026
papercut bundle examples/deadline-panic-paper/main.tex --bundle-out clean_submission.zip --dry-run
papercut pages examples/deadline-panic-paper/submission_clean.pdf --venue neurips-2026 --fail-on-error
papercut doctor
```

To check a **trusted** manuscript against a fresh local build instead of auditing
an existing PDF, run `papercut compile-check path/to/main.tex --format json`
(or `--format html --output dossier.html`). This opt-in command runs pdfLaTeX
twice with shell escape disabled on a temporary copy of the local inputs
recognized by Paper Cuts. The root manuscript and staged inputs must not be
symlinks or use symlinked paths within the project. The source directory is
not modified. The report includes findings from the new PDF and log, or the
first compiler error.
Without pdfLaTeX (or with `--dry-run`) compilation is reported as `NOT_RUN`.

Use ordinary `preflight` for untrusted documents: a temporary directory is
**not** an operating-system sandbox. Projects that require additional build
steps, external resources, or a different TeX engine should be built separately
and checked with `preflight --pdf ... --log ...`.

## Detailed workflow

![Paper Cuts full component architecture](assets/architecture.png)

1. **Resolve the TeX tree (`tex_inspector.py`)**: Walks from the root `.tex` file across `\input` and `\include` children while stripping comments. Parses `.bib`, `.bbl`, `.aux`, and `.log` to catch literal `??` markers, undefined citations, undefined `\ref` keys, unused figure/table labels, missing `\includegraphics` paths, `\vspace{-...}` and `\addtolength` margin hacks, `.log` overfull boxes, and `\write18` shell-escape hazards.
2. **Inspect the binary PDF (`pdf_inspector.py`)**: Reads `/Type /Pages` and `/Type /Page` trees (including compressed `/ObjStm` and `/FlateDecode` streams) in pure Python. Verifies `/MediaBox` dimensions, flags `/Subtype /Type3` and unembedded fonts (`/FontDescriptor` lacking `/FontFile*`), spots nearly empty trailing overflow pages, and reads `/Info` plus XMP XML packets for `/Author` and local-path leaks.
3. **Apply dated venue policies (`venue_profiles.py`)**: Evaluates findings against dated rules retrieved `2026-12-08`. When `--venue` is omitted, Paper Cuts uses `generic-latex` and marks venue-specific page caps, paper sizes, and double-blind policies as `UNKNOWN` rather than guessing.
4. **Guard double-blind identity and build clean bundles (`blind_and_bundle.py`)**: Scans active TeX commands (`\author`, `\thanks`, `[final]`, Acknowledgments, non-anonymous URLs/emails) and PDF metadata without ever auto-deleting author prose. Packages only allowlisted `.tex`, `.bib`, `.bbl`, `.sty`/`.cls`, and referenced figures into a clean `.zip` (`--dry-run` supported).
5. **Emit safe diffs and dossiers (`reporters.py`)**: Generates fuzzy BibTeX typo diffs and `\pdfinfo` strip snippets, plus terminal, JSON, Markdown, and offline dark-mode HTML **Camera-Ready Preflight Dossier** reports with inline SVG Page Budget and MediaBox gauges.

## Built-in venue rules

| Venue ID | Main-body cap | Exempt sections | Double-blind | Paper size | Min font |
| --- | --- | --- | --- | --- | --- |
| `generic-latex` | Unverified | Unverified | Unverified | Unverified | Unverified |
| `neurips-2026` | 9 pages | Refs, checklist, appendix | Yes | US Letter | 10 pt |
| `icml-2026` | 8 pages | Impact, refs, appendix | Yes | US Letter | 10 pt |
| `acl-2026` | 8 pages | Limitations, ethics, refs, appendix | Yes | A4 | 11 pt |
| `ieee-conf` | 8 pages | None (`references_exempt=False`) | No (varies) | US Letter | 10 pt |
| `arxiv-source` | None | All | No | US Letter or A4 | None |

## Commands and options

| Command | Purpose |
| --- | --- |
| `papercut preflight [TARGET]` | Full TeX, PDF, venue, double-blind, and fix-preview triage |
| `papercut pages [TARGET]` | Check page budget, MediaBox paper size, and overflow stubs |
| `papercut refs [TARGET]` | Check `??` markers, BibTeX/BBL citations, `\ref`/`\label`, and figure paths |
| `papercut layout [TARGET]` | Check margin/spacing hacks, overfull `\hbox`/`\vbox`, and PDF font embedding |
| `papercut blind [TARGET]` | Scan TeX sources and PDF `/Info` + XMP metadata for double-blind leaks |
| `papercut bundle [TARGET]` | Package allowlisted clean submission `.zip` excluding `.git`, `.aux`, and `.log` |
| `papercut fix [TARGET]` | Emit non-destructive citation typo and `\pdfinfo` metadata diffs |
| `papercut venues` | List dated, source-cited venue rules (`retrieved 2026-12-08`) |
| `papercut demo` | Run preflight triage on `examples/deadline-panic-paper/` |
| `papercut install-host HOST --workspace DIR` | Copy portable `/papercut` skill into `claude`, `antigravity`, `codex`, or `cursor` |
| `papercut doctor` | Verify Python runtime, optional PDF tools, and demo fixtures |

Supported options: `--venue`, `--tex`, `--pdf`, `--bib`, `--log`, `--bundle-out`, `--fail-on-error`, `--fix-preview`, `--config`, `--output`, `--format {terminal,json,markdown,html}`, `--verbose`, `--quiet`, `--dry-run`, `--help`, `--version`.

## Testing

Run the standard-library test suite from the repository root:

```shell
python -m unittest discover -s tests -v
```

## Status

Version 0.1.0 is verified with `unittest` on Python 3.11 in the `smk` Conda environment, covering zero-dependency TeX tree parsing, pure-Python binary PDF inspection, double-blind scanning, allowlisted `.zip` bundling, and CLI reporting. A GitHub Actions CI matrix for Python 3.10, 3.11, and 3.12 lives in `.github/workflows/ci.yml`.

## License

MIT. Copyright (c) 2026 Himanshu Tripathi.
