# Venue Policy Schema & Five-State Taxonomy

All built-in venue policies in `engine/venue_profiles.py` carry explicit source URLs and a retrieval date (`2026-12-08`).

## Built-in Venues

| Venue ID | Main-Body Cap | Exempt Sections | Double-Blind | Paper Size (pt) | Min Body Font | Source URL |
| --- | --- | --- | --- | --- | --- | --- |
| `generic-latex` | Unverified (`None`) | Unverified | Unverified | Unverified | Unverified | `https://www.latex-project.org/` |
| `neurips-2026` | 9 pages | References, checklist, appendix | Yes | US Letter (`612 x 792`) | 10 pt | `https://neurips.cc/Conferences/2026/CallForPapers` |
| `icml-2026` | 8 pages | Impact, references, appendix | Yes | US Letter (`612 x 792`) | 10 pt | `https://icml.cc/Conferences/2026/AuthorInstructions` |
| `acl-2026` | 8 pages | Limitations, ethics, refs, appendix | Yes | A4 (`595.28 x 841.89`) | 11 pt | `https://aclrollingreview.org/cfp` |
| `ieee-conf` | 8 pages | None (`references_exempt=False`) | No (varies) | US Letter (`612 x 792`) | 10 pt | `https://www.ieee.org/conferences/publishing/templates.html` |
| `arxiv-source` | None | All | No | US Letter or A4 | None | `https://info.arxiv.org/help/submit_tex.html` |

## Five-State Finding Taxonomy

1. `PASS`: Rule verified cleanly against concrete TeX/PDF evidence.
2. `FAIL`: Hard technical or venue-policy violation (e.g., `??` markers, undefined citations/refs, Type 3 or unembedded fonts, margin hacks, double-blind leaks, hard page overflow).
3. `WARNING`: Risky condition requiring human verification (e.g., total pages > main-body limit when references are exempt, unused figure/table labels, minor overfull boxes).
4. `NOT_RUN`: Check skipped because a required artifact was not supplied (e.g., no `.pdf` or no `.log`).
5. `UNKNOWN`: Venue-specific rule unverified because `--venue` was omitted (`generic-latex`) or `.bib`/`.bbl` is absent.
