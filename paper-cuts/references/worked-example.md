# Worked Example: Triage on `examples/deadline-panic-paper/`

## 1. Run the Broken Demo Fixture

```shell
papercut demo --verbose
```

Against `neurips-2026`, Paper Cuts reports **Desk-Reject Magnet** and flags:

1. **`PC-TEX-01` (FAIL)**: `main.tex:19` contains literal `Table ??`.
2. **`PC-REF-01` (FAIL)**: `\cite{vaswani2017atention}` is missing from `refs.bib` (suggests `vaswani2017attention`).
3. **`PC-REF-02` (FAIL)**: `\ref{fig:missing_ablation}` has no `\label`, and `tab:unused_hyperparams` in `sections/method.tex` is never cited.
4. **`PC-REF-03` (FAIL)**: `figures/nonexistent_chart.png` does not exist on disk.
5. **`PC-LAY-01` (FAIL)**: `\vspace{-14pt}` and `\addtolength{\textheight}{0.2in}` detected in `main.tex`.
6. **`PC-LAY-02` (FAIL)**: `main.log` reports `Overfull \hbox (14.82pt too wide)` at lines `42--45`.
7. **`PC-LAY-03` (FAIL)**: `\documentclass[9pt]{article}` violates NeurIPS 2026 minimum `10pt`.
8. **`PC-PAGE-01` (WARNING)** & **`PC-PAGE-02` (FAIL)**: `submission_leaky.pdf` is 10 pages with a 25-character stub on page 10.
9. **`PC-PDF-02` (FAIL)**: `PKBitmapFallback` (`Type3`) and unembedded `NimbusRomNo9L-Regu` detected.
10. **`PC-BLIND-01` (FAIL)**: `[final]`, `\author{Jane Doe...}`, `\thanks{...}`, `github.com/janedoe/...`, Acknowledgments, `/Author (Jane Doe)`, and XMP `dc:creator` leaked.

## 2. Inspect Non-Destructive Diffs & Clean PDF Control

```shell
papercut fix examples/deadline-panic-paper --venue neurips-2026
papercut pages examples/deadline-panic-paper/submission_clean.pdf --venue neurips-2026 --fail-on-error
```

`submission_clean.pdf` passes `PC-PAGE-01`, `PC-PAGE-02`, and `PC-PDF-01` cleanly (8 pages, US Letter `612x792pt`, embedded fonts, zero metadata leaks).
