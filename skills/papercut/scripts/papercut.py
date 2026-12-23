#!/usr/bin/env python3
"""Paper Cuts (`papercut`) — Grumpy conference program chair LaTeX & PDF preflight CLI."""

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from engine.blind_and_bundle import build_submission_bundle, scan_double_blind
from engine.models import ALIAS, PROJECT_NAME, VERSION, PaperReport, PreflightFinding
from engine.pdf_inspector import (
    HAS_FITZ,
    HAS_PYPDF,
    PDFFONTS_BIN,
    PDFINFO_BIN,
    evaluate_pdf_findings,
    inspect_pdf_file,
)
from engine.reporters import (
    render_html_dossier,
    render_json,
    render_markdown,
    render_terminal,
)
from engine.tex_inspector import evaluate_tex_findings, inspect_tex_tree
from engine.venue_profiles import list_venues, resolve_venue

HOST_TARGETS = {
    "claude": Path(".claude") / "skills" / "papercut",
    "antigravity": Path(".agents") / "skills" / "papercut",
    "codex": Path(".codex") / "skills" / "papercut",
    "cursor": Path(".cursor") / "skills" / "papercut",
}


def _find_demo_dir() -> Path | None:
    candidates = [
        SCRIPT_DIR.parent.parent / "examples" / "deadline-panic-paper",
        SCRIPT_DIR.parent / "examples" / "deadline-panic-paper",
        SCRIPT_DIR.parent.parent.parent / "examples" / "deadline-panic-paper",
    ]
    for cand in candidates:
        if cand.is_dir():
            return cand.resolve()
    return None


def _find_skill_source() -> Path:
    candidates = [
        Path.cwd() / "skills" / "papercut",
        SCRIPT_DIR.parent,
        SCRIPT_DIR.parent.parent / "skills" / "papercut",
    ]
    for parent in SCRIPT_DIR.parents:
        candidates.append(parent / "skills" / "papercut")
        candidates.append(parent / "skill")
    for cand in candidates:
        if (cand / "SKILL.md").is_file():
            return cand
    raise FileNotFoundError("Could not locate bundled SKILL.md directory.")


def _load_config(path_str: str | None) -> dict[str, Any]:
    if not path_str:
        return {}
    p = Path(path_str)
    if not p.is_file():
        raise FileNotFoundError(f"Config file not found: {p}")
    return json.loads(p.read_text(encoding="utf-8"))


def _write_or_print(text: str, output_path: str | None, *, dry_run: bool = False) -> None:
    if output_path:
        if dry_run:
            print(f"[dry-run] Would write {len(text)} bytes to {output_path}")
            return
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
        print(f"Wrote report to {out}")
    else:
        sys.stdout.write(text)


def _resolve_inputs(
    target_arg: str | None,
    tex_arg: str | None,
    pdf_arg: str | None,
) -> tuple[Path | None, Path | None]:
    tex_path = Path(tex_arg) if tex_arg else None
    pdf_path = Path(pdf_arg) if pdf_arg else None

    if target_arg:
        t = Path(target_arg)
        if t.is_dir():
            if tex_path is None:
                if (t / "main.tex").is_file():
                    tex_path = t / "main.tex"
                else:
                    found_tex = sorted(t.glob("*.tex"))
                    if found_tex:
                        tex_path = found_tex[0]
            if pdf_path is None:
                for preferred in ("submission_leaky.pdf", "main.pdf", "paper.pdf"):
                    if (t / preferred).is_file():
                        pdf_path = t / preferred
                        break
                if pdf_path is None and tex_path is not None and tex_path.with_suffix(".pdf").is_file():
                    pdf_path = tex_path.with_suffix(".pdf")
                elif pdf_path is None:
                    found_pdf = sorted(t.glob("*.pdf"))
                    if found_pdf:
                        pdf_path = found_pdf[0]
        elif t.suffix.lower() == ".tex":
            if tex_path is None:
                tex_path = t
            if pdf_path is None and t.with_suffix(".pdf").is_file():
                pdf_path = t.with_suffix(".pdf")
        elif t.suffix.lower() == ".pdf":
            if pdf_path is None:
                pdf_path = t
        else:
            raise ValueError(f"Target must be a .tex file, .pdf file, or paper directory: {t}")

    return tex_path, pdf_path


def _add_common_flags(p: argparse.ArgumentParser, *, is_subparser: bool = False) -> None:
    sup = argparse.SUPPRESS
    p.add_argument("--venue", default=sup if is_subparser else None, help="Target venue ID (neurips-2026, icml-2026, acl-2026, ieee-conf, arxiv-source).")
    p.add_argument("--tex", metavar="FILE", default=sup if is_subparser else None, help="Root LaTeX .tex file.")
    p.add_argument("--pdf", metavar="FILE", default=sup if is_subparser else None, help="Compiled PDF file.")
    p.add_argument("--bib", metavar="FILE", default=sup if is_subparser else None, help="Optional explicit .bib file.")
    p.add_argument("--log", metavar="FILE", default=sup if is_subparser else None, help="Optional explicit LaTeX .log file.")
    p.add_argument("--bundle-out", metavar="ZIP", default=sup if is_subparser else None, help="Output path for clean allowlisted submission .zip.")
    p.add_argument("--fail-on-error", action="store_true", default=sup if is_subparser else False, help="Exit with code 1 if any FAIL finding is present.")
    p.add_argument("--fix-preview", action="store_true", default=sup if is_subparser else False, help="Include non-destructive fix diff previews in output.")
    p.add_argument("--config", metavar="FILE", default=sup if is_subparser else None, help="Load JSON configuration defaults.")
    p.add_argument("--output", "-o", metavar="FILE", default=sup if is_subparser else None, help="Write report output to FILE instead of stdout.")
    p.add_argument(
        "--format",
        "-f",
        choices=["terminal", "json", "markdown", "html"],
        default=sup if is_subparser else None,
        help="Output format (default: terminal).",
    )
    p.add_argument("--verbose", "-v", action="store_true", default=sup if is_subparser else False, help="Show full evidence, red-pen notes, and fix diffs.")
    p.add_argument("--quiet", "-q", action="store_true", default=sup if is_subparser else False, help="Print one-line verdict summary only.")
    p.add_argument("--dry-run", action="store_true", default=sup if is_subparser else False, help="Preview file writes and bundle contents without writing to disk.")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=ALIAS,
        description=(
            f"{PROJECT_NAME} v{VERSION} — Grumpy conference program chair with a red pen. "
            "Catches TeX ref bugs, margin cheats, page overflows, Type 3 fonts, and double-blind leaks."
        ),
    )
    parser.add_argument("--version", action="version", version=f"{PROJECT_NAME} ({ALIAS}) {VERSION}")
    _add_common_flags(parser, is_subparser=False)

    sub_common = argparse.ArgumentParser(add_help=False)
    _add_common_flags(sub_common, is_subparser=True)

    sub = parser.add_subparsers(dest="command", required=True)

    for cmd_name, cmd_help in (
        ("compile-check", "Compile a trusted manuscript with optional pdfLaTeX in a temporary directory and preflight the result."),
        ("preflight", "Run full TeX + PDF + venue + double-blind preflight triage."),
        ("pages", "Check PDF page budget, MediaBox dimensions, and trailing overflow stubs."),
        ("refs", "Check ?? markers, BibTeX/BBL citations, \\ref/\\label, and figure paths."),
        ("layout", "Check margin/vspace hacks, .log overfull boxes, font embedding, and Type 3 fonts."),
        ("blind", "Scan TeX sources and PDF /Info + XMP metadata for double-blind identity leaks."),
        ("bundle", "Package an allowlisted clean submission .zip excluding .git, .aux, and .log."),
        ("fix", "Emit non-destructive diff previews (cite typos, \\pdfinfo strip) without deleting prose."),
    ):
        p_cmd = sub.add_parser(cmd_name, parents=[sub_common], help=cmd_help)
        p_cmd.add_argument("target", nargs="?", default=None, help="Paper directory, .tex file, or .pdf file.")

    sub.add_parser("venues", parents=[sub_common], help="List dated, source-cited conference and archive venue rules.")
    sub.add_parser("demo", parents=[sub_common], help="Run full preflight triage on examples/deadline-panic-paper/.")

    p_host = sub.add_parser("install-host", parents=[sub_common], help="Copy portable /papercut skill into a workspace host.")
    p_host.add_argument("host", choices=sorted(HOST_TARGETS), help="Target AI host (claude, antigravity, codex, cursor).")
    p_host.add_argument("--workspace", default=".", help="Workspace directory path (default: .).")

    sub.add_parser("doctor", parents=[sub_common], help="Verify Python runtime, optional PDF tools, and demo fixtures.")
    return parser


def _build_verdict(findings: list[PreflightFinding], *, venue_explicit: bool) -> tuple[str, str]:
    fails = sum(1 for f in findings if f.status == "FAIL")
    warns = sum(1 for f in findings if f.status == "WARNING")
    if fails > 0:
        return (
            "Desk-Reject Magnet",
            "I did not even need to read your abstract to reject this. Fix the FAIL items before the portal closes.",
        )
    if not venue_explicit:
        return (
            "Venue Unverified",
            "Generic LaTeX hygiene ran cleanly, but without --venue your page cap, paper size, and blind rules stay UNKNOWN.",
        )
    if warns > 0:
        return (
            "Triage Required",
            "Survivable, barely. Clear these warnings before Reviewer #2 blames your typesetting.",
        )
    return (
        "Ready to Upload",
        "Mechanically clean. Fine—you live to face Reviewer #2.",
    )


def _run_pipeline(
    command: str,
    *,
    tex_path: Path | None,
    pdf_path: Path | None,
    bib_path: Path | None,
    log_path: Path | None,
    venue_id: str | None,
    bundle_out: Path | None,
    dry_run: bool,
) -> PaperReport:
    venue, venue_explicit = resolve_venue(venue_id)

    tex_res = None
    if tex_path is not None:
        if not tex_path.is_file():
            raise FileNotFoundError(f"TeX file not found: {tex_path}")
        tex_res = inspect_tex_tree(tex_path, explicit_bib=bib_path, explicit_log=log_path)

    pdf_res = None
    if pdf_path is not None:
        if not pdf_path.is_file():
            raise FileNotFoundError(f"PDF file not found: {pdf_path}")
        pdf_res = inspect_pdf_file(pdf_path)

    all_findings: list[PreflightFinding] = []
    all_fixes: list[dict[str, Any]] = []

    if tex_res is not None:
        tf, tfixes = evaluate_tex_findings(tex_res, venue, venue_explicit=venue_explicit)
        all_findings.extend(tf)
        all_fixes.extend(tfixes)
    else:
        for rid, cat, title in (
            ("PC-TEX-01", "refs", "Unresolved '??' Reference Placeholders"),
            ("PC-REF-01", "refs", "Undefined BibTeX / BBL Citations"),
            ("PC-REF-02", "refs", "Cross-References & Unused Labels"),
            ("PC-REF-03", "refs", "Missing Figure or Included TeX Paths"),
            ("PC-LAY-01", "layout", "Margin, Spacing, or Micro-Font Template Hacks"),
        ):
            all_findings.append(
                PreflightFinding(
                    rule_id=rid,
                    category=cat,
                    title=title,
                    status="NOT_RUN",
                    message="No .tex file supplied; skipped TeX source inspection.",
                )
            )

    pf, pfixes = evaluate_pdf_findings(pdf_res, venue, venue_explicit=venue_explicit)
    all_findings.extend(pf)
    all_fixes.extend(pfixes)

    bf, blind_summary, bfixes = scan_double_blind(tex_res, pdf_res, venue, venue_explicit=venue_explicit)
    all_findings.extend(bf)
    all_fixes.extend(bfixes)

    bundle_summary: dict[str, Any] = {}
    if command == "bundle" or bundle_out is not None:
        if tex_res is None:
            all_findings.append(
                PreflightFinding(
                    rule_id="PC-BUN-01",
                    category="bundle",
                    title="Clean Allowlisted Submission Bundle",
                    status="NOT_RUN",
                    message="Cannot build a source bundle without a root .tex file.",
                )
            )
        else:
            out_zip = bundle_out or (tex_res.root_tex.parent / f"{tex_res.root_tex.stem}_submission.zip")
            bun_f, bundle_summary = build_submission_bundle(tex_res, bundle_out=out_zip, dry_run=dry_run)
            all_findings.append(bun_f)

    # Filter findings by subcommand focus when a focused subcommand is chosen
    if command == "pages":
        findings = [f for f in all_findings if f.category == "pages" or f.rule_id == "PC-PDF-01"]
    elif command == "refs":
        findings = [f for f in all_findings if f.category == "refs"]
    elif command == "layout":
        findings = [f for f in all_findings if f.category == "layout" or f.rule_id == "PC-PDF-02"]
    elif command == "blind":
        findings = [f for f in all_findings if f.category == "blind"]
    elif command == "bundle":
        findings = [f for f in all_findings if f.category == "bundle" or f.rule_id in {"PC-REF-03", "PC-SEC-01"}]
    else:
        findings = all_findings

    verdict, quip = _build_verdict(findings, venue_explicit=venue_explicit)
    tex_summary = (
        {
            "tex_files": [str(p) for p in tex_res.tex_files],
            "bib_keys_count": len(tex_res.bib_keys),
            "bbl_keys_count": len(tex_res.bbl_keys),
            "cites_count": len(tex_res.cites_used),
            "labels_count": len(tex_res.labels),
            "margin_hacks": tex_res.margin_hacks,
            "overfull_boxes": tex_res.overfull_boxes,
            "question_marks": len(tex_res.question_marks),
        }
        if tex_res
        else {}
    )
    pdf_summary = (
        {
            "backend": pdf_res.backend,
            "page_count": pdf_res.page_count,
            "mediaboxes_pt": pdf_res.mediaboxes_pt,
            "type3_fonts": pdf_res.type3_fonts,
            "unembedded_fonts": pdf_res.unembedded_fonts,
            "nearly_empty_pages": pdf_res.nearly_empty_pages,
            "page_char_counts": pdf_res.page_char_counts,
            "metadata": pdf_res.metadata,
            "xmp_metadata": pdf_res.xmp_metadata,
        }
        if pdf_res
        else {}
    )

    report = PaperReport(
        command=command,
        venue=venue,
        venue_explicit=venue_explicit,
        tex_path=str(tex_res.root_tex) if tex_res else None,
        pdf_path=str(pdf_res.pdf_path) if pdf_res else None,
        findings=findings,
        tex_summary=tex_summary,
        pdf_summary=pdf_summary,
        blind_summary=blind_summary,
        bundle_summary=bundle_summary,
        fix_suggestions=all_fixes,
        verdict=verdict,
        verdict_quip=quip,
        timestamp=datetime.now(timezone.utc).isoformat(timespec="seconds"),
    )
    report.compute_counts()
    return report


def _compile_check(tex_path: Path, venue_id: str | None, dry_run: bool) -> PaperReport:
    """Compile trusted, self-contained projects only; ordinary preflight stays passive."""
    project_dir = tex_path.parent.resolve()

    def resolve_input(path: Path) -> Path:
        # Staging copies regular files, not links. Reject a linked file or
        # directory component before discovery replaces its manuscript name.
        for part in (path, *path.parents):
            if part == project_dir:
                break
            if part.is_symlink():
                raise ValueError(f"compile-check does not support symlink inputs: {part}")
        return path.resolve(strict=True)

    source = resolve_input(project_dir / tex_path.name)
    if not source.is_file() or source.suffix.lower() != ".tex":
        raise ValueError("compile-check requires a root .tex file.")

    def inspect(tex=None, pdf=None, log=None):
        return _run_pipeline(
            "compile-check", tex_path=tex, pdf_path=pdf, bib_path=None, log_path=log,
            venue_id=venue_id, bundle_out=None, dry_run=dry_run,
        )

    compiler = shutil.which("pdflatex")
    diagnostic = ""
    if dry_run or compiler is None:
        report = inspect()
        status = "NOT_RUN"
        message = "Dry run; did not compile." if dry_run else "pdfLaTeX is not installed; did not compile."
    else:
        with tempfile.TemporaryDirectory(prefix="papercut-") as temp:
            work = Path(temp)
            # Stage the same local manuscript inputs as the submission bundler. Do
            # not import a previous PDF, log, aux file, or executable build config.
            out = Path(tempfile.mkdtemp(dir=work))
            tree = inspect_tex_tree(source, resolve_input=resolve_input)
            for path in {*tree.tex_files, *tree.bib_files, *tree.bbl_files, *tree.figure_files, *tree.sty_cls_files}:
                if not path.is_relative_to(source.parent) or not path.is_file() or path == source.with_suffix(".pdf"):
                    continue
                relative = path.relative_to(source.parent)
                staged = work / relative
                staged.parent.mkdir(parents=True, exist_ok=True)
                # TeX writes a separate .aux per included chapter but doesn't
                # create intermediate folders inside -output-directory.
                (out / relative.parent).mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, staged)
            root = work / source.name
            # A separate output directory prevents a staged figure or previous
            # build ever being mistaken for the result. Keep the real job name
            # so TeX finds the manuscript's existing bibliography (.bbl).
            log, pdf = out / root.with_suffix(".log").name, out / root.with_suffix(".pdf").name
            args = [
                compiler, "-no-shell-escape", "-no-parse-first-line", "-interaction=nonstopmode",
                "-halt-on-error", f"-output-directory={out.name}", f"./{root.name}",
            ]
            status = "FAIL"
            try:
                # A second pass resolves normal cross-references. Never invoke
                # project recipes, latexmkrc, bibliography tools or shell commands.
                for _ in range(2):
                    # Keep auxiliary files for references, not a first-pass PDF
                    # or log that could mask a failed or empty final pass.
                    pdf.unlink(missing_ok=True)
                    log.unlink(missing_ok=True)
                    result = subprocess.run(
                        args, cwd=work, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL, timeout=60, env={**os.environ, "openout_any": "p"},
                    )
                    if result.returncode != 0:
                        break
                if result.returncode == 0 and pdf.is_file() and log.is_file():
                    status, message = "PASS", "pdfLaTeX produced a fresh PDF and log in two passes."
                else:
                    message = f"pdfLaTeX did not produce a complete build (exit {result.returncode})."
            except subprocess.TimeoutExpired:
                message = "pdfLaTeX timed out after 60 seconds on one pass."
            except OSError as error:
                message = f"Could not run pdfLaTeX: {error.strerror}."
            if status == "FAIL" and log.is_file():
                with log.open(encoding="utf-8", errors="replace") as stream:
                    diagnostic = next((line.strip()[:300] for line in stream if line.startswith("!")), "")
            # Never analyze a partial or pre-existing PDF. Even on compilation
            # failure a fresh log may contain useful diagnostics.
            report = inspect(root, pdf if status == "PASS" else None, log if log.is_file() else None)
            # Temp files are cleaned on return; point readers back to their sources.
            def display_path(value: str) -> str:
                path = Path(value)
                if path.is_relative_to(out):
                    return f"{path.relative_to(out)} (temporary build)"
                if path.is_relative_to(work):
                    return str(source.parent / path.relative_to(work))
                return value

            for finding in report.findings:
                if finding.file_path:
                    finding.file_path = display_path(finding.file_path)
            report.tex_summary["tex_files"] = [display_path(p) for p in report.tex_summary.get("tex_files", [])]
            for entry in (*report.tex_summary.get("margin_hacks", []),
                          *report.blind_summary.get("tex_leaks", []), *report.fix_suggestions):
                if entry.get("file"):
                    entry["file"] = display_path(entry["file"])
            if report.pdf_path:
                report.pdf_path = display_path(report.pdf_path)
    report.tex_path = str(source)
    report.findings.insert(0, PreflightFinding(
        rule_id="PC-COMPILE-01", category="compile", title="Optional pdfLaTeX compile check",
        status=status, message=message, evidence=diagnostic,
    ))
    if status == "NOT_RUN":
        report.verdict, report.verdict_quip = "Compile Not Run", message
    else:
        report.verdict, report.verdict_quip = _build_verdict(report.findings, venue_explicit=report.venue_explicit)
    report.compute_counts()
    return report


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        cfg = _load_config(args.config)
    except (FileNotFoundError, json.JSONDecodeError) as err:
        sys.stderr.write(f"Configuration error: {err}\n")
        return 2

    venue_id = args.venue if args.venue is not None else cfg.get("venue")
    tex_arg = args.tex or cfg.get("tex")
    pdf_arg = args.pdf or cfg.get("pdf")
    bib_arg = args.bib or cfg.get("bib")
    log_arg = args.log or cfg.get("log")
    bundle_out_arg = args.bundle_out or cfg.get("bundle_out")
    fail_on_error = bool(args.fail_on_error or cfg.get("fail_on_error", False))
    fix_preview = bool(args.fix_preview or cfg.get("fix_preview", False))
    fmt = (args.format or cfg.get("format") or "terminal").lower()
    output_path = args.output or cfg.get("output")
    verbose = bool(args.verbose or cfg.get("verbose", False) or fix_preview)
    quiet = bool(args.quiet or cfg.get("quiet", False))
    dry_run = bool(args.dry_run)

    cmd = args.command

    if cmd == "venues":
        venues = list_venues()
        if fmt == "json":
            _write_or_print(json.dumps([v.to_dict() for v in venues], indent=2) + "\n", output_path, dry_run=dry_run)
        elif fmt == "markdown":
            md = [
                "| Venue ID | Name | Main-Body Limit | Paper Size | Double-Blind | Retrieved |",
                "| --- | --- | --- | --- | --- | --- |",
            ]
            for v in venues:
                lim = f"{v.main_body_page_limit}p" if v.main_body_page_limit else "Unverified / None"
                db = "Yes" if v.double_blind is True else ("No" if v.double_blind is False else "Unknown")
                md.append(f"| `{v.venue_id}` | {v.name} | {lim} | {v.page_size_name} | {db} | {v.retrieved_date} |")
            _write_or_print("\n".join(md) + "\n", output_path, dry_run=dry_run)
        else:
            lines = [f"{PROJECT_NAME} ({ALIAS}) — Built-in Venue Profiles", ""]
            for v in venues:
                lim = f"{v.main_body_page_limit}p" if v.main_body_page_limit else "n/a"
                db = "blind" if v.double_blind else ("open" if v.double_blind is False else "unverified")
                lines.append(
                    f"  {v.venue_id:<14} limit={lim:<4} | {db:<10} | {v.page_size_name:<25} | retrieved {v.retrieved_date}"
                )
                lines.append(f"                 {v.policy_url}")
            _write_or_print("\n".join(lines) + "\n", output_path, dry_run=dry_run)
        return 0

    if cmd == "doctor":
        demo_dir = _find_demo_dir()
        info = {
            "tool": PROJECT_NAME,
            "alias": ALIAS,
            "version": VERSION,
            "python": platform.python_version(),
            "platform": platform.platform(),
            "zero_dependency_core": True,
            "optional_pypdf": HAS_PYPDF,
            "optional_fitz": HAS_FITZ,
            "optional_pdfinfo": bool(PDFINFO_BIN),
            "optional_pdffonts": bool(PDFFONTS_BIN),
            "demo_fixture": str(demo_dir) if demo_dir else "missing",
        }
        if fmt == "json":
            _write_or_print(json.dumps(info, indent=2) + "\n", output_path, dry_run=dry_run)
        else:
            lines = [
                f"{PROJECT_NAME} ({ALIAS} v{VERSION}) Doctor",
                f"  Python            : {info['python']} ({platform.system()})",
                "  Zero-Dep Core     : OK (stdlib TeX/Bib/Log/AUX + binary PDF parser)",
                f"  pypdf / fitz      : pypdf={HAS_PYPDF}, fitz={HAS_FITZ} (optional)",
                f"  Poppler CLI       : pdfinfo={bool(PDFINFO_BIN)}, pdffonts={bool(PDFFONTS_BIN)} (optional)",
                f"  Demo Fixture      : {info['demo_fixture']}",
            ]
            _write_or_print("\n".join(lines) + "\n", output_path, dry_run=dry_run)
        return 0

    if cmd == "install-host":
        src = _find_skill_source()
        dest = Path(args.workspace).resolve() / HOST_TARGETS[args.host]
        if dry_run:
            print(f"[dry-run] Would copy {src} -> {dest}")
            return 0
        if dest.exists():
            shutil.rmtree(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(src, dest, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        print(f"Installed /papercut skill for {args.host} at {dest}")
        return 0

    if cmd == "demo":
        demo_dir = _find_demo_dir()
        if demo_dir is None:
            sys.stderr.write("Demo fixture examples/deadline-panic-paper not found.\n")
            return 2
        if venue_id is None:
            venue_id = "neurips-2026"
        tex_path, pdf_path = _resolve_inputs(str(demo_dir), tex_arg, pdf_arg)
    else:
        try:
            tex_path, pdf_path = _resolve_inputs(args.target, tex_arg, pdf_arg)
        except ValueError as err:
            sys.stderr.write(f"Error: {err}\n")
            return 2

    if tex_path is None and pdf_path is None:
        sys.stderr.write("Error: Provide a paper directory, .tex file (--tex), or .pdf file (--pdf).\n")
        return 2

    try:
        if cmd == "compile-check":
            if tex_path is None or pdf_arg or log_arg or bib_arg or bundle_out_arg:
                raise ValueError("compile-check takes a TeX source tree, not --pdf, --log, --bib or --bundle-out.")
            report = _compile_check(tex_path, venue_id, dry_run)
        else:
            report = _run_pipeline(
                cmd,
                tex_path=tex_path,
                pdf_path=pdf_path,
                bib_path=Path(bib_arg) if bib_arg else None,
                log_path=Path(log_arg) if log_arg else None,
                venue_id=venue_id,
                bundle_out=Path(bundle_out_arg) if bundle_out_arg else None,
                dry_run=dry_run,
            )
    except (FileNotFoundError, ValueError) as err:
        sys.stderr.write(f"Error: {err}\n")
        return 2

    if cmd == "fix" and fmt == "terminal":
        if not report.fix_suggestions:
            _write_or_print("No automated diff previews available for this paper (and Paper Cuts never auto-deletes prose).\n", output_path, dry_run=dry_run)
        else:
            blocks = [f"{PROJECT_NAME} ({ALIAS}) — Non-Destructive Fix Previews", ""]
            for fix in report.fix_suggestions:
                blocks.append(f"* {fix['summary']} [{Path(fix['file']).name}]")
                blocks.append(fix["diff"])
                blocks.append("")
            _write_or_print("\n".join(blocks), output_path, dry_run=dry_run)
    elif fmt == "json":
        _write_or_print(render_json(report), output_path, dry_run=dry_run)
    elif fmt == "markdown":
        _write_or_print(render_markdown(report), output_path, dry_run=dry_run)
    elif fmt == "html":
        _write_or_print(render_html_dossier(report), output_path, dry_run=dry_run)
    else:
        _write_or_print(render_terminal(report, verbose=verbose, quiet=quiet), output_path, dry_run=dry_run)

    if fail_on_error and report.counts.get("FAIL", 0) > 0:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
