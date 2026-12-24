"""Pure-Python LaTeX, BibTeX, BBL, AUX, and LOG preflight inspector."""

from __future__ import annotations

import difflib
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from engine.models import PreflightFinding, VenueProfile

CITE_CMD_RE = re.compile(
    r"\\(?:cite|citep|citet|citealp|citealt|citeauthor|citeyear|autocite|textcite|parencite|footcite)"
    r"(?:\[[^\]]*\]){0,2}\{([^}]+)\}"
)
LABEL_RE = re.compile(r"\\label\{([^}]+)\}")
REF_RE = re.compile(r"\\(?:eq|page|auto|c|C|namec|labelc)?ref\*?\{([^}]+)\}|\\hyperref\[([^\]]+)\]")
INPUT_RE = re.compile(r"\\(?:input|include|subfile)\{([^}]+)\}")
BIB_CMD_RE = re.compile(r"\\(?:bibliography|addbibresource)\{([^}]+)\}")
GRAPHICS_PATH_RE = re.compile(r"\\graphicspath\{\s*((?:\{[^}]+\}\s*)+)\}")
INCLUDEGRAPHICS_RE = re.compile(r"\\includegraphics(?:\[[^\]]*\])?\{([^}]+)\}")
DOCCLASS_RE = re.compile(r"\\documentclass(?:\[([^\]]*)\])?\{([^}]+)\}")
USEPACKAGE_RE = re.compile(r"\\usepackage(?:\[([^\]]*)\])?\{([^}]+)\}")

# Margin / spacing abuse patterns
VSPACE_NEG_RE = re.compile(r"\\vspace\*?\{\s*(-\s*[\d.]+\s*(?:pt|mm|cm|em|ex|in|\\baselineskip))\s*\}")
ADDTOLENGTH_RE = re.compile(
    r"\\addtolength\{\\(textheight|textwidth|oddsidemargin|evensidemargin|topmargin|headsep|footskip|columnsep)\}\{([^}]+)\}"
)
SETLENGTH_TIGHT_RE = re.compile(
    r"\\setlength\{\\(parskip|itemsep|topsep|parsep|floatsep|textfloatsep|abovecaptionskip|belowcaptionskip)\}\{\s*(-\s*[\d.]+|0pt)"
)
LINESPREAD_RE = re.compile(r"\\linespread\{\s*(0?\.\d+)\s*\}")
BASESTRETCH_RE = re.compile(r"\\renewcommand\{\\baselinestretch\}\{\s*(0?\.\d+)\s*\}")
TINY_FONT_RE = re.compile(r"\\(tiny|scriptsize)\b")

# Security / build hazards
WRITE18_RE = re.compile(r"\\(?:immediate\s*)?write18\b")
SHELL_ESCAPE_RE = re.compile(r"--shell-escape\b")
MINTED_RE = re.compile(r"\\usepackage(?:\[([^\]]*)\])?\{minted\}")

# Bib / BBL / AUX / LOG patterns
BIB_KEY_RE = re.compile(r"@\w+\s*\{\s*([^,\s]+)\s*,")
BBL_KEY_RE = re.compile(r"\\bibitem(?:\[[^\]]*\])?\{([^}]+)\}")
AUX_NEWLABEL_RE = re.compile(r"\\newlabel\{([^}]+)\}")
LOG_OVERFULL_RE = re.compile(r"Overfull \\(hbox|vbox) \(([\d.]+)pt too (?:wide|high)\).*?(?:lines? (\d+(?:--\d+)?))?", re.IGNORECASE)
LOG_UNDEF_REF_RE = re.compile(r"LaTeX Warning: Reference `([^']+)' on page (\S+) undefined")
LOG_UNDEF_CITE_RE = re.compile(r"LaTeX Warning: Citation `([^']+)' on page (\S+) undefined")
DOUBLE_Q_RE = re.compile(r"(?<![A-Za-z0-9\\])\?\?(?![A-Za-z0-9])")


def strip_tex_comments(line: str) -> str:
    """Strip unescaped `%` comments from a single TeX line."""
    out: list[str] = []
    escaped = False
    for ch in line:
        if escaped:
            out.append(ch)
            escaped = False
            continue
        if ch == "\\":
            out.append(ch)
            escaped = True
            continue
        if ch == "%":
            break
        out.append(ch)
    return "".join(out)


@dataclass
class TexInspectionResult:
    root_tex: Path
    tex_files: list[Path] = field(default_factory=list)
    bib_files: list[Path] = field(default_factory=list)
    bbl_files: list[Path] = field(default_factory=list)
    log_file: Path | None = None
    aux_file: Path | None = None
    figure_files: list[Path] = field(default_factory=list)
    missing_figures: list[dict[str, Any]] = field(default_factory=list)
    sty_cls_files: list[Path] = field(default_factory=list)
    doc_class: str = ""
    doc_options: list[str] = field(default_factory=list)
    packages: list[tuple[str, str]] = field(default_factory=list)
    labels: dict[str, tuple[Path, int]] = field(default_factory=dict)
    aux_labels: set[str] = field(default_factory=set)
    refs_used: list[tuple[str, Path, int]] = field(default_factory=list)
    bib_keys: set[str] = field(default_factory=set)
    bbl_keys: set[str] = field(default_factory=set)
    cites_used: list[tuple[str, Path, int]] = field(default_factory=list)
    question_marks: list[tuple[Path, int, str]] = field(default_factory=list)
    margin_hacks: list[dict[str, Any]] = field(default_factory=list)
    overfull_boxes: list[dict[str, Any]] = field(default_factory=list)
    log_undef_refs: list[tuple[str, str]] = field(default_factory=list)
    log_undef_cites: list[tuple[str, str]] = field(default_factory=list)
    security_hazards: list[dict[str, Any]] = field(default_factory=list)
    include_cycles: list[str] = field(default_factory=list)
    missing_includes: list[dict[str, Any]] = field(default_factory=list)
    raw_lines_by_file: dict[Path, list[str]] = field(default_factory=dict)


def _resolve_tex_include(
    base_dir: Path, root_dir: Path, raw_target: str, resolve_input: Callable[[Path], Path],
) -> Path | None:
    cand_rel = raw_target.strip()
    candidates = [
        base_dir / cand_rel,
        base_dir / f"{cand_rel}.tex",
        root_dir / cand_rel,
        root_dir / f"{cand_rel}.tex",
    ]
    for cand in candidates:
        if cand.is_file():
            return resolve_input(cand)
    return None


def _resolve_figure_path(
    root_dir: Path, search_dirs: list[Path], raw_path: str, resolve_input: Callable[[Path], Path],
) -> Path | None:
    rel = raw_path.strip()
    exts = ["", ".pdf", ".png", ".jpg", ".jpeg", ".eps", ".svg"]
    for base in [root_dir, *search_dirs]:
        for ext in exts:
            cand = base / f"{rel}{ext}" if ext and not rel.lower().endswith(ext) else base / rel
            if cand.is_file():
                return resolve_input(cand)
    return None


def inspect_tex_tree(
    root_tex_path: Path,
    *,
    explicit_bib: Path | None = None,
    explicit_log: Path | None = None,
    resolve_input: Callable[[Path], Path] = Path.resolve,
) -> TexInspectionResult:
    """Walk root `.tex`, included `.tex` files, `.bib`/`.bbl`, `.aux`, and `.log`."""
    root_tex = resolve_input(root_tex_path)
    root_dir = root_tex.parent
    res = TexInspectionResult(root_tex=root_tex)

    visited_tex: set[Path] = set()
    queue: list[Path] = [root_tex]
    graphics_dirs: list[Path] = []
    include_graphics_refs: list[tuple[str, Path, int]] = []
    bib_declarations: list[tuple[Path, str]] = []

    while queue:
        cur = queue.pop(0)
        if cur in visited_tex:
            continue
        visited_tex.add(cur)
        res.tex_files.append(cur)

        try:
            text = cur.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        lines = text.splitlines()
        res.raw_lines_by_file[cur] = lines

        for lineno, raw_line in enumerate(lines, start=1):
            clean = strip_tex_comments(raw_line)
            if not clean.strip():
                continue

            # Document class & packages
            m_dc = DOCCLASS_RE.search(clean)
            if m_dc and not res.doc_class:
                res.doc_class = m_dc.group(2).strip()
                if m_dc.group(1):
                    res.doc_options = [opt.strip() for opt in m_dc.group(1).split(",") if opt.strip()]

            for m_pkg in USEPACKAGE_RE.finditer(clean):
                opts = (m_pkg.group(1) or "").strip()
                for pkg_name in m_pkg.group(2).split(","):
                    p = pkg_name.strip()
                    if p:
                        res.packages.append((p, opts))
                        local_sty = root_dir / f"{p}.sty"
                        if local_sty.is_file():
                            sty = resolve_input(local_sty)
                            if sty not in res.sty_cls_files:
                                res.sty_cls_files.append(sty)
                        if p == "geometry" and ("margin=" in opts or "top=" in opts or "bottom=" in opts):
                            res.margin_hacks.append(
                                {
                                    "kind": "geometry-override",
                                    "file": str(cur),
                                    "line": lineno,
                                    "snippet": clean.strip(),
                                }
                            )

            # Minted without finalizecache
            m_minted = MINTED_RE.search(clean)
            if m_minted and "finalizecache" not in (m_minted.group(1) or ""):
                res.security_hazards.append(
                    {
                        "kind": "minted-shell-escape",
                        "file": str(cur),
                        "line": lineno,
                        "snippet": clean.strip(),
                        "detail": "minted requires --shell-escape unless frozen/finalizecache is enabled.",
                    }
                )

            if WRITE18_RE.search(clean) or SHELL_ESCAPE_RE.search(clean):
                res.security_hazards.append(
                    {
                        "kind": "shell-escape",
                        "file": str(cur),
                        "line": lineno,
                        "snippet": clean.strip(),
                        "detail": "\\write18 or --shell-escape is rejected by camera-ready build servers and arXiv.",
                    }
                )

            # \input / \include / \subfile
            for m_inc in INPUT_RE.finditer(clean):
                target = m_inc.group(1).strip()
                if target.startswith("/") or ".." in Path(target).parts:
                    res.security_hazards.append(
                        {
                            "kind": "path-traversal",
                            "file": str(cur),
                            "line": lineno,
                            "snippet": clean.strip(),
                            "detail": f"Include path {target!r} escapes the submission root.",
                        }
                    )
                resolved = _resolve_tex_include(cur.parent, root_dir, target, resolve_input)
                if resolved is None:
                    res.missing_includes.append({"target": target, "file": str(cur), "line": lineno})
                elif resolved in visited_tex or resolved in queue:
                    if resolved == cur:
                        res.include_cycles.append(f"{cur.name} -> {resolved.name}")
                else:
                    queue.append(resolved)

            # \graphicspath
            m_gp = GRAPHICS_PATH_RE.search(clean)
            if m_gp:
                for grp in re.findall(r"\{([^}]+)\}", m_gp.group(1)):
                    gp_dir = root_dir / grp
                    if gp_dir.is_dir() and gp_dir not in graphics_dirs:
                        graphics_dirs.append(gp_dir)

            # \includegraphics
            for m_ig in INCLUDEGRAPHICS_RE.finditer(clean):
                fig_target = m_ig.group(1).strip()
                if fig_target:
                    include_graphics_refs.append((fig_target, cur, lineno))

            # \bibliography / \addbibresource
            for m_bib in BIB_CMD_RE.finditer(clean):
                for bname in m_bib.group(1).split(","):
                    b = bname.strip()
                    if b:
                        bib_declarations.append((cur.parent, b))

            # Labels and Refs
            for m_lbl in LABEL_RE.finditer(clean):
                lbl = m_lbl.group(1).strip()
                if lbl:
                    res.labels.setdefault(lbl, (cur, lineno))

            for m_ref in REF_RE.finditer(clean):
                ref_key = (m_ref.group(1) or m_ref.group(2) or "").strip()
                for part in ref_key.split(","):
                    p = part.strip()
                    if p:
                        res.refs_used.append((p, cur, lineno))

            # Citations
            for m_cite in CITE_CMD_RE.finditer(clean):
                for key in m_cite.group(1).split(","):
                    k = key.strip()
                    if k:
                        res.cites_used.append((k, cur, lineno))

            # Unresolved ?? markers
            if DOUBLE_Q_RE.search(clean):
                res.question_marks.append((cur, lineno, clean.strip()))

            # Margin hacks & font size cheating
            m_vs = VSPACE_NEG_RE.search(clean)
            if m_vs:
                res.margin_hacks.append(
                    {
                        "kind": "negative-vspace",
                        "file": str(cur),
                        "line": lineno,
                        "snippet": clean.strip(),
                    }
                )
            m_atl = ADDTOLENGTH_RE.search(clean)
            if m_atl:
                res.margin_hacks.append(
                    {
                        "kind": "addtolength-layout",
                        "file": str(cur),
                        "line": lineno,
                        "snippet": clean.strip(),
                    }
                )
            m_sl = SETLENGTH_TIGHT_RE.search(clean)
            if m_sl:
                res.margin_hacks.append(
                    {
                        "kind": "tight-spacing",
                        "file": str(cur),
                        "line": lineno,
                        "snippet": clean.strip(),
                    }
                )
            m_ls = LINESPREAD_RE.search(clean) or BASESTRETCH_RE.search(clean)
            if m_ls:
                res.margin_hacks.append(
                    {
                        "kind": "baseline-squeeze",
                        "file": str(cur),
                        "line": lineno,
                        "snippet": clean.strip(),
                    }
                )
            m_tf = TINY_FONT_RE.search(clean)
            if m_tf:
                res.margin_hacks.append(
                    {
                        "kind": "micro-font",
                        "file": str(cur),
                        "line": lineno,
                        "snippet": clean.strip(),
                    }
                )

    # Check local .cls
    if res.doc_class:
        local_cls = root_dir / f"{res.doc_class}.cls"
        if local_cls.is_file():
            res.sty_cls_files.append(resolve_input(local_cls))

    # Resolve figures
    seen_figs: set[Path] = set()
    for fig_raw, src_file, lineno in include_graphics_refs:
        resolved_fig = _resolve_figure_path(root_dir, graphics_dirs, fig_raw, resolve_input)
        if resolved_fig is None:
            res.missing_figures.append({"target": fig_raw, "file": str(src_file), "line": lineno})
        elif resolved_fig not in seen_figs:
            seen_figs.add(resolved_fig)
            res.figure_files.append(resolved_fig)

    # Discover .bib files
    bib_candidates: list[Path] = []
    if explicit_bib and explicit_bib.is_file():
        bib_candidates.append(resolve_input(explicit_bib))
    for declaring_dir, bname in bib_declarations:
        # Preserve root-relative lookups, then try the declaring subfile's folder.
        for base in dict.fromkeys((root_dir, declaring_dir)):
            matches = [resolve_input(p) for p in (base / bname, base / f"{bname}.bib") if p.is_file()]
            if matches:
                bib_candidates.extend(p for p in matches if p not in bib_candidates)
                break
    if not bib_candidates:
        for found_bib in sorted(root_dir.glob("*.bib")):
            bib = resolve_input(found_bib)
            if bib not in bib_candidates:
                bib_candidates.append(bib)
    res.bib_files = bib_candidates

    for bp in res.bib_files:
        btxt = bp.read_text(encoding="utf-8", errors="replace")
        for m in BIB_KEY_RE.finditer(btxt):
            res.bib_keys.add(m.group(1).strip())

    # Discover .bbl
    bbl_cand = root_tex.with_suffix(".bbl")
    if bbl_cand.is_file():
        res.bbl_files.append(resolve_input(bbl_cand))
        bbl_txt = bbl_cand.read_text(encoding="utf-8", errors="replace")
        for m in BBL_KEY_RE.finditer(bbl_txt):
            res.bbl_keys.add(m.group(1).strip())

    # Discover .aux
    aux_cand = root_tex.with_suffix(".aux")
    if aux_cand.is_file():
        res.aux_file = aux_cand.resolve()
        aux_txt = aux_cand.read_text(encoding="utf-8", errors="replace")
        for m in AUX_NEWLABEL_RE.finditer(aux_txt):
            res.aux_labels.add(m.group(1).strip())

    # Discover .log
    log_cand = explicit_log if (explicit_log and explicit_log.is_file()) else root_tex.with_suffix(".log")
    if log_cand.is_file():
        res.log_file = log_cand.resolve()
        log_txt = log_cand.read_text(encoding="utf-8", errors="replace")
        for m in LOG_OVERFULL_RE.finditer(log_txt):
            res.overfull_boxes.append(
                {
                    "box_type": m.group(1),
                    "overflow_pt": float(m.group(2)),
                    "lines": m.group(3) or "unknown",
                }
            )
        for m in LOG_UNDEF_REF_RE.finditer(log_txt):
            res.log_undef_refs.append((m.group(1), m.group(2)))
        for m in LOG_UNDEF_CITE_RE.finditer(log_txt):
            res.log_undef_cites.append((m.group(1), m.group(2)))

    return res


def evaluate_tex_findings(
    tex_res: TexInspectionResult,
    venue: VenueProfile,
    *,
    venue_explicit: bool,
) -> tuple[list[PreflightFinding], list[dict[str, Any]]]:
    """Convert raw TeX inspection facts into 5-state findings and safe fix suggestions."""
    findings: list[PreflightFinding] = []
    fix_suggestions: list[dict[str, Any]] = []

    # 1. PC-TEX-01: Unresolved ?? markers
    if tex_res.question_marks:
        first_file, first_line, snippet = tex_res.question_marks[0]
        findings.append(
            PreflightFinding(
                rule_id="PC-TEX-01",
                category="refs",
                title="Unresolved '??' Reference Placeholders",
                status="FAIL",
                message=f"Found {len(tex_res.question_marks)} literal '??' marker(s) in TeX source.",
                file_path=str(first_file),
                line=first_line,
                evidence=snippet,
                suggestion="Replace '??' placeholders with real \\ref{...} or \\cite{...} keys and re-run LaTeX + BibTeX.",
            )
        )
    else:
        findings.append(
            PreflightFinding(
                rule_id="PC-TEX-01",
                category="refs",
                title="Unresolved '??' Reference Placeholders",
                status="PASS",
                message="Zero literal '??' placeholders found across resolved TeX files.",
                file_path=str(tex_res.root_tex),
            )
        )

    # 2. PC-REF-01: Citations against .bib / .bbl and .log
    known_cites = tex_res.bib_keys | tex_res.bbl_keys
    missing_cites: list[tuple[str, Path, int]] = []
    if known_cites:
        for key, fpath, lineno in tex_res.cites_used:
            if key not in known_cites:
                missing_cites.append((key, fpath, lineno))

    log_missing_cite_keys = {k for k, _ in tex_res.log_undef_cites}
    if missing_cites or log_missing_cite_keys:
        details: list[str] = []
        for key, fpath, lineno in missing_cites[:5]:
            close = difflib.get_close_matches(key, sorted(known_cites), n=1, cutoff=0.6)
            hint = f" (did you mean '{close[0]}'?)" if close else ""
            details.append(f"{fpath.name}:{lineno} -> {key}{hint}")
            if close:
                lines = tex_res.raw_lines_by_file.get(fpath, [])
                old_line = lines[lineno - 1] if 0 < lineno <= len(lines) else ""
                new_line = old_line.replace(key, close[0]) if old_line else ""
                diff_txt = f"--- {fpath.name}:{lineno}\n+++ {fpath.name}:{lineno}\n- {old_line}\n+ {new_line}"
                fix_suggestions.append(
                    {
                        "id": f"fix-cite-{key}",
                        "kind": "cite-typo",
                        "file": str(fpath),
                        "line": lineno,
                        "summary": f"Replace undefined citation key '{key}' with closest BibTeX match '{close[0]}'",
                        "diff": diff_txt,
                    }
                )
        for key in sorted(log_missing_cite_keys):
            if all(k != key for k, _, _ in missing_cites):
                details.append(f"{tex_res.log_file.name if tex_res.log_file else 'log'} -> {key}")
        first_f = str(missing_cites[0][1]) if missing_cites else str(tex_res.log_file or tex_res.root_tex)
        first_l = missing_cites[0][2] if missing_cites else None
        findings.append(
            PreflightFinding(
                rule_id="PC-REF-01",
                category="refs",
                title="Undefined BibTeX / BBL Citations",
                status="FAIL",
                message=f"Detected {len(missing_cites) or len(log_missing_cite_keys)} undefined citation key(s).",
                file_path=first_f,
                line=first_l,
                evidence="; ".join(details),
                suggestion="Add missing BibTeX entries or fix typo'd citation keys (see `papercut fix` preview).",
                diff_preview=fix_suggestions[-1]["diff"] if fix_suggestions else "",
            )
        )
    elif not tex_res.cites_used:
        findings.append(
            PreflightFinding(
                rule_id="PC-REF-01",
                category="refs",
                title="Undefined BibTeX / BBL Citations",
                status="PASS",
                message="No citation commands requiring BibTeX lookup.",
                file_path=str(tex_res.root_tex),
            )
        )
    elif not known_cites:
        findings.append(
            PreflightFinding(
                rule_id="PC-REF-01",
                category="refs",
                title="Undefined BibTeX / BBL Citations",
                status="UNKNOWN",
                message="Found \\cite commands in TeX, but no .bib or .bbl file was found to verify keys.",
                file_path=str(tex_res.root_tex),
                suggestion="Pass --bib refs.bib or build the .bbl file before preflight.",
            )
        )
    else:
        findings.append(
            PreflightFinding(
                rule_id="PC-REF-01",
                category="refs",
                title="Undefined BibTeX / BBL Citations",
                status="PASS",
                message=f"All {len(tex_res.cites_used)} citation usage(s) resolve cleanly against {len(known_cites)} .bib/.bbl key(s).",
                file_path=str(tex_res.root_tex),
            )
        )

    # 3. PC-REF-02: Undefined cross-references & unused labels
    known_labels = set(tex_res.labels.keys()) | tex_res.aux_labels
    undef_refs = [(k, f, l) for k, f, l in tex_res.refs_used if k not in known_labels]
    used_ref_keys = {k for k, _, _ in tex_res.refs_used}
    unused_labels = [k for k in tex_res.labels if k not in used_ref_keys and not k.startswith("sec:")]

    if undef_refs or tex_res.log_undef_refs:
        ev = "; ".join(f"{f.name}:{l} -> \\ref{{{k}}}" for k, f, l in undef_refs[:5])
        if not ev and tex_res.log_undef_refs:
            ev = "; ".join(f"log page {p} -> {k}" for k, p in tex_res.log_undef_refs[:5])
        findings.append(
            PreflightFinding(
                rule_id="PC-REF-02",
                category="refs",
                title="Undefined Cross-References (\\ref / \\label)",
                status="FAIL",
                message=f"Found {len(undef_refs) + len(tex_res.log_undef_refs)} undefined cross-reference(s).",
                file_path=str(undef_refs[0][1]) if undef_refs else str(tex_res.log_file or tex_res.root_tex),
                line=undef_refs[0][2] if undef_refs else None,
                evidence=ev,
                suggestion="Define the missing \\label{...} or fix the reference key spelling.",
            )
        )
    elif unused_labels:
        findings.append(
            PreflightFinding(
                rule_id="PC-REF-02",
                category="refs",
                title="Cross-References & Unused Labels",
                status="WARNING",
                message=f"All \\ref keys resolve, but {len(unused_labels)} figure/table/equation label(s) are never cited in prose.",
                file_path=str(tex_res.labels[unused_labels[0]][0]),
                line=tex_res.labels[unused_labels[0]][1],
                evidence=", ".join(unused_labels[:6]),
                suggestion="Reference every figure, table, and equation in the text or remove orphaned labels.",
            )
        )
    else:
        findings.append(
            PreflightFinding(
                rule_id="PC-REF-02",
                category="refs",
                title="Cross-References & Unused Labels",
                status="PASS",
                message=f"All {len(tex_res.refs_used)} cross-reference(s) resolve and no figure/table labels are orphaned.",
                file_path=str(tex_res.root_tex),
            )
        )

    # 4. PC-REF-03: Missing figures & broken \input/\include
    if tex_res.missing_figures or tex_res.missing_includes:
        bad = tex_res.missing_figures + tex_res.missing_includes
        findings.append(
            PreflightFinding(
                rule_id="PC-REF-03",
                category="refs",
                title="Missing Figure or Included TeX Paths",
                status="FAIL",
                message=f"{len(bad)} referenced figure(s) or \\input file(s) do not exist on disk.",
                file_path=bad[0]["file"],
                line=bad[0]["line"],
                evidence=", ".join(item["target"] for item in bad[:5]),
                suggestion="Verify relative paths from the root .tex file or add the missing files before bundling.",
            )
        )
    else:
        findings.append(
            PreflightFinding(
                rule_id="PC-REF-03",
                category="refs",
                title="Missing Figure or Included TeX Paths",
                status="PASS",
                message=f"All {len(tex_res.figure_files)} figure path(s) and {len(tex_res.tex_files)} TeX file(s) resolved.",
                file_path=str(tex_res.root_tex),
            )
        )

    # 5. PC-LAY-01: Margin hacks, negative vspace, baseline squeeze
    if tex_res.margin_hacks:
        first = tex_res.margin_hacks[0]
        findings.append(
            PreflightFinding(
                rule_id="PC-LAY-01",
                category="layout",
                title="Margin, Spacing, or Micro-Font Template Hacks",
                status="FAIL" if any(h["kind"] in {"negative-vspace", "addtolength-layout", "baseline-squeeze", "geometry-override"} for h in tex_res.margin_hacks) else "WARNING",
                message=f"Detected {len(tex_res.margin_hacks)} layout/spacing hack(s) that risk desk-rejection.",
                file_path=first["file"],
                line=first["line"],
                evidence="; ".join(f"{Path(h['file']).name}:{h['line']} ({h['kind']})" for h in tex_res.margin_hacks[:4]),
                suggestion="Remove negative \\vspace, \\addtolength margin edits, and \\linespread shrinks; trim prose or move proofs to appendix instead.",
            )
        )
    else:
        findings.append(
            PreflightFinding(
                rule_id="PC-LAY-01",
                category="layout",
                title="Margin, Spacing, or Micro-Font Template Hacks",
                status="PASS",
                message="No negative \\vspace, margin overrides, or baseline-squeeze hacks detected.",
                file_path=str(tex_res.root_tex),
            )
        )

    # 6. PC-LAY-02: Overfull \hbox / \vbox from .log
    if tex_res.log_file is None:
        findings.append(
            PreflightFinding(
                rule_id="PC-LAY-02",
                category="layout",
                title="LaTeX Log Overfull Box Overflow",
                status="NOT_RUN",
                message="No .log file found; skipping overfull \\hbox/\\vbox check.",
                suggestion="Compile with pdflatex/latexmk or pass --log main.log to audit overfull margins.",
            )
        )
    elif tex_res.overfull_boxes:
        worst = max(tex_res.overfull_boxes, key=lambda b: b["overflow_pt"])
        status = "FAIL" if worst["overflow_pt"] >= 10.0 else "WARNING"
        findings.append(
            PreflightFinding(
                rule_id="PC-LAY-02",
                category="layout",
                title="LaTeX Log Overfull Box Overflow",
                status=status,
                message=f"Found {len(tex_res.overfull_boxes)} overfull box warning(s) in {tex_res.log_file.name}; worst is {worst['overflow_pt']:.2f}pt.",
                file_path=str(tex_res.log_file),
                evidence=f"Overfull \\{worst['box_type']} ({worst['overflow_pt']:.2f}pt) at line(s) {worst['lines']}",
                suggestion="Wrap wide equations/tables, add \\allowbreak, or tighten column tables so text stays inside margins.",
            )
        )
    else:
        findings.append(
            PreflightFinding(
                rule_id="PC-LAY-02",
                category="layout",
                title="LaTeX Log Overfull Box Overflow",
                status="PASS",
                message=f"Zero overfull \\hbox/\\vbox warnings reported in {tex_res.log_file.name}.",
                file_path=str(tex_res.log_file),
            )
        )

    # 7. PC-LAY-03: Venue Font Size & Package Alignment
    if not venue_explicit or venue.min_body_font_pt is None:
        findings.append(
            PreflightFinding(
                rule_id="PC-LAY-03",
                category="layout",
                title="Venue Body Font & Style Alignment",
                status="UNKNOWN",
                message="No venue policy selected (or no fixed font cap); venue body-font rule is unverified.",
                file_path=str(tex_res.root_tex),
                suggestion="Pass --venue (e.g. --venue neurips-2026 or --venue acl-2026) to verify font/package rules.",
            )
        )
    else:
        font_opt = next((o for o in tex_res.doc_options if re.fullmatch(r"\d+(?:\.\d+)?pt", o)), None)
        if font_opt:
            pts = float(font_opt.replace("pt", ""))
            if pts < venue.min_body_font_pt:
                findings.append(
                    PreflightFinding(
                        rule_id="PC-LAY-03",
                        category="layout",
                        title="Venue Body Font & Style Alignment",
                        status="FAIL",
                        message=f"\\documentclass specifies {pts:g}pt, below {venue.venue_id} minimum ({venue.min_body_font_pt:g}pt).",
                        file_path=str(tex_res.root_tex),
                        evidence=f"\\documentclass[{','.join(tex_res.doc_options)}]{{{tex_res.doc_class}}}",
                        suggestion=f"Set documentclass font option to {venue.min_body_font_pt:g}pt or use the official {venue.venue_id} style file.",
                    )
                )
            else:
                findings.append(
                    PreflightFinding(
                        rule_id="PC-LAY-03",
                        category="layout",
                        title="Venue Body Font & Style Alignment",
                        status="PASS",
                        message=f"Document class font option ({pts:g}pt) meets {venue.venue_id} minimum ({venue.min_body_font_pt:g}pt).",
                        file_path=str(tex_res.root_tex),
                    )
                )
        else:
            findings.append(
                PreflightFinding(
                    rule_id="PC-LAY-03",
                    category="layout",
                    title="Venue Body Font & Style Alignment",
                    status="PASS",
                    message=f"Document class `{tex_res.doc_class or 'article'}` uses default style sizing; verify official `{venue.venue_id}` package.",
                    file_path=str(tex_res.root_tex),
                )
            )

    # 8. PC-SEC-01: Shell-escape and path traversal hazards
    if tex_res.security_hazards:
        h0 = tex_res.security_hazards[0]
        findings.append(
            PreflightFinding(
                rule_id="PC-SEC-01",
                category="security",
                title="Shell-Escape & Unsafe Path Hazards",
                status="FAIL",
                message=f"Found {len(tex_res.security_hazards)} build-server hazard(s) (\\write18, un-frozen minted, or path escape).",
                file_path=h0["file"],
                line=h0["line"],
                evidence=h0["detail"],
                suggestion="Remove \\write18, freeze minted cache (finalizecache), and keep all \\input paths inside the submission folder.",
            )
        )
    else:
        findings.append(
            PreflightFinding(
                rule_id="PC-SEC-01",
                category="security",
                title="Shell-Escape & Unsafe Path Hazards",
                status="PASS",
                message="No \\write18, --shell-escape, or directory traversal hazards found.",
                file_path=str(tex_res.root_tex),
            )
        )

    return findings, fix_suggestions
