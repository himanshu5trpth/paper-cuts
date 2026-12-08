"""Double-blind anonymization scanner and allowlisted submission ZIP bundler."""

from __future__ import annotations

import re
import zipfile
from pathlib import Path
from typing import Any

from engine.models import PreflightFinding, VenueProfile
from engine.pdf_inspector import PdfInspectionResult
from engine.tex_inspector import TexInspectionResult, strip_tex_comments

AUTHOR_CMD_RE = re.compile(r"\\author(?:\[[^\]]*\])?\{(.*)")
THANKS_RE = re.compile(r"\\(?:thanks|affil|affiliation|institute|email|orcidlink)\{([^}]*)\}")
ACKS_RE = re.compile(r"\\(?:section\*?\{acknowledg?ments?\}|begin\{(?:acks|acknowledgments?)\})", re.IGNORECASE)
FINAL_OPT_RE = re.compile(r"\\(?:neuripsfinalcopy|aclfinalcopy|icmlaccepted)\b")
FINAL_PKG_RE = re.compile(r"\\usepackage\[([^\]]*\bfinal\b[^\]]*)\]\{(?:neurips|icml|acl)[^}]*\}")
URL_RE = re.compile(r"(?:https?://)?(?:www\.)?(?:github\.com|gitlab\.com|bitbucket\.org|huggingface\.co|arxiv\.org/abs)/[^\s\}\)\"']+", re.IGNORECASE)
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")

EXCLUDED_NAMES = {
    ".git",
    ".DS_Store",
    "Thumbs.db",
    "__pycache__",
    ".pytest_cache",
}
EXCLUDED_SUFFIXES = {
    ".aux",
    ".log",
    ".out",
    ".toc",
    ".lof",
    ".lot",
    ".fdb_latexmk",
    ".fls",
    ".synctex.gz",
    ".blg",
    ".bak",
    ".tmp",
    ".zip",
}


def scan_double_blind(
    tex_res: TexInspectionResult | None,
    pdf_res: PdfInspectionResult | None,
    venue: VenueProfile,
    *,
    venue_explicit: bool,
) -> tuple[list[PreflightFinding], dict[str, Any], list[dict[str, Any]]]:
    """Scan TeX source tree and PDF metadata for double-blind identity leaks.

    Safety rule: Never auto-deletes authorship blocks or scientific prose.
    """
    tex_leaks: list[dict[str, Any]] = []
    pdf_leaks: list[str] = list(pdf_res.metadata_leaks) if pdf_res else []
    fix_suggestions: list[dict[str, Any]] = []

    if tex_res is not None:
        for tex_file in tex_res.tex_files:
            lines = tex_res.raw_lines_by_file.get(tex_file, [])
            for lineno, raw in enumerate(lines, start=1):
                clean = strip_tex_comments(raw)
                if not clean.strip():
                    continue

                if FINAL_OPT_RE.search(clean) or FINAL_PKG_RE.search(clean):
                    tex_leaks.append(
                        {
                            "kind": "camera-ready-flag",
                            "file": str(tex_file),
                            "line": lineno,
                            "snippet": clean.strip(),
                        }
                    )

                m_auth = AUTHOR_CMD_RE.search(clean)
                if m_auth:
                    body_low = m_auth.group(1).lower()
                    if "anonymous" not in body_low and "double-blind" not in body_low and "review" not in body_low:
                        tex_leaks.append(
                            {
                                "kind": "author-block",
                                "file": str(tex_file),
                                "line": lineno,
                                "snippet": clean.strip(),
                            }
                        )

                m_th = THANKS_RE.search(clean)
                if m_th and "anonymous" not in m_th.group(1).lower():
                    tex_leaks.append(
                        {
                            "kind": "thanks-or-affiliation",
                            "file": str(tex_file),
                            "line": lineno,
                            "snippet": clean.strip(),
                        }
                    )

                if ACKS_RE.search(clean):
                    tex_leaks.append(
                        {
                            "kind": "acknowledgments-section",
                            "file": str(tex_file),
                            "line": lineno,
                            "snippet": clean.strip(),
                        }
                    )

                for m_url in URL_RE.finditer(clean):
                    u = m_url.group(0)
                    if "anonymous" not in u.lower() and "4open.science" not in u.lower():
                        tex_leaks.append(
                            {
                                "kind": "identifying-url",
                                "file": str(tex_file),
                                "line": lineno,
                                "snippet": u,
                            }
                        )

                for m_em in EMAIL_RE.finditer(clean):
                    em = m_em.group(0)
                    if "anonymous" not in em.lower() and "example." not in em.lower():
                        tex_leaks.append(
                            {
                                "kind": "email-address",
                                "file": str(tex_file),
                                "line": lineno,
                                "snippet": em,
                            }
                        )

    if pdf_leaks:
        fix_suggestions.append(
            {
                "id": "fix-pdfinfo-strip",
                "kind": "pdf-metadata-strip",
                "file": str(tex_res.root_tex) if tex_res else "main.tex",
                "line": 1,
                "summary": "Clear PDF /Author, /Title, /Creator, and /Producer metadata via \\pdfinfo without touching TeX prose",
                "diff": (
                    "--- a/main.tex\n"
                    "+++ b/main.tex\n"
                    "@@ preamble @@\n"
                    "+ \\pdfinfo{\n"
                    "+   /Author ()\n"
                    "+   /Title ()\n"
                    "+   /Creator ()\n"
                    "+   /Producer ()\n"
                    "+ }"
                ),
            }
        )

    findings: list[PreflightFinding] = []
    if tex_res is None and pdf_res is None:
        findings.append(
            PreflightFinding(
                rule_id="PC-BLIND-01",
                category="blind",
                title="Double-Blind Identity Leak Scan",
                status="NOT_RUN",
                message="Neither TeX nor PDF input was provided for anonymization scanning.",
            )
        )
    elif not venue_explicit or venue.double_blind is None:
        total = len(tex_leaks) + len(pdf_leaks)
        ev = "; ".join(
            [f"{Path(x['file']).name}:{x['line']} ({x['kind']})" for x in tex_leaks[:3]] + pdf_leaks[:3]
        )
        findings.append(
            PreflightFinding(
                rule_id="PC-BLIND-01",
                category="blind",
                title="Double-Blind Identity Leak Scan",
                status="UNKNOWN",
                message=(
                    f"Double-blind policy is unverified for {venue.venue_id} (pass --venue). "
                    f"Advisory scan saw {total} potential identity signal(s)."
                ),
                evidence=ev,
                suggestion="Pass --venue neurips-2026 / icml-2026 / acl-2026 to enforce double-blind checks.",
            )
        )
    elif venue.double_blind is False:
        findings.append(
            PreflightFinding(
                rule_id="PC-BLIND-01",
                category="blind",
                title="Double-Blind Identity Leak Scan",
                status="PASS",
                message=f"{venue.venue_id} is not double-blind by default; identity blocks are permitted.",
                evidence=f"Advisory signals noticed: {len(tex_leaks)} TeX, {len(pdf_leaks)} PDF metadata.",
            )
        )
    else:
        if tex_leaks or pdf_leaks:
            ev_items = [f"{Path(x['file']).name}:{x['line']} ({x['kind']}: {x['snippet'][:45]})" for x in tex_leaks[:4]]
            ev_items.extend(pdf_leaks[:4])
            first_file = tex_leaks[0]["file"] if tex_leaks else (str(pdf_res.pdf_path) if pdf_res else None)
            first_line = tex_leaks[0]["line"] if tex_leaks else None
            findings.append(
                PreflightFinding(
                    rule_id="PC-BLIND-01",
                    category="blind",
                    title="Double-Blind Identity Leak Scan",
                    status="FAIL",
                    message=(
                        f"Detected {len(tex_leaks)} TeX leak(s) and {len(pdf_leaks)} PDF metadata leak(s) "
                        f"under strict double-blind policy ({venue.venue_id})."
                    ),
                    file_path=first_file,
                    line=first_line,
                    evidence="; ".join(ev_items),
                    suggestion=(
                        "Toggle the venue anonymous mode, remove Acknowledgments/GitHub links manually, and clear "
                        "PDF metadata with \\pdfinfo (Paper Cuts never auto-deletes author prose)."
                    ),
                    diff_preview=fix_suggestions[-1]["diff"] if fix_suggestions else "",
                )
            )
        else:
            findings.append(
                PreflightFinding(
                    rule_id="PC-BLIND-01",
                    category="blind",
                    title="Double-Blind Identity Leak Scan",
                    status="PASS",
                    message=f"Zero TeX author/URL/acks leaks and zero PDF /Author metadata leaks for {venue.venue_id}.",
                )
            )

    summary = {
        "double_blind_required": venue.double_blind,
        "tex_leaks": tex_leaks,
        "pdf_leaks": pdf_leaks,
    }
    return findings, summary, fix_suggestions


def build_submission_bundle(
    tex_res: TexInspectionResult,
    *,
    bundle_out: Path,
    dry_run: bool = False,
) -> tuple[PreflightFinding, dict[str, Any]]:
    """Package only allowlisted submission files into a clean `.zip` archive."""
    root_dir = tex_res.root_tex.parent.resolve()
    allowed_set: set[Path] = set()
    for p in [*tex_res.tex_files, *tex_res.bib_files, *tex_res.bbl_files, *tex_res.figure_files, *tex_res.sty_cls_files]:
        rp = p.resolve()
        try:
            rp.relative_to(root_dir)
            if rp.is_file():
                allowed_set.add(rp)
        except ValueError:
            continue

    included: list[dict[str, Any]] = []
    for p in sorted(allowed_set):
        rel = p.relative_to(root_dir).as_posix()
        included.append({"path": rel, "bytes": p.stat().st_size})

    excluded: list[dict[str, str]] = []
    for p in sorted(root_dir.rglob("*")):
        if any(part in EXCLUDED_NAMES for part in p.relative_to(root_dir).parts):
            if p.is_file() or p.name == ".git":
                excluded.append({"path": p.relative_to(root_dir).as_posix(), "reason": "VCS / cache artifact"})
            continue
        if not p.is_file():
            continue
        rp = p.resolve()
        if rp in allowed_set:
            continue
        rel = rp.relative_to(root_dir).as_posix()
        if p.suffix.lower() in EXCLUDED_SUFFIXES or p.name.endswith(".synctex.gz"):
            excluded.append({"path": rel, "reason": "LaTeX build/aux artifact"})
        elif p.suffix.lower() == ".pdf":
            excluded.append({"path": rel, "reason": "Unreferenced compiled PDF"})
        else:
            excluded.append({"path": rel, "reason": "Not referenced by root TeX allowlist"})

    out_path = bundle_out.resolve()
    if not dry_run:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for item in included:
                zf.write(root_dir / item["path"], arcname=item["path"])

    has_bbl = any(item["path"].endswith(".bbl") for item in included)
    status = "PASS" if included else "FAIL"
    msg = (
        f"{'[dry-run] Would write' if dry_run else 'Wrote'} clean allowlisted bundle "
        f"({len(included)} file(s) included, {len(excluded)} excluded) -> {out_path}"
    )
    if not has_bbl and tex_res.bib_files:
        status = "WARNING"
        msg += " (no .bbl found yet; arXiv requires generated .bbl alongside .tex)"

    finding = PreflightFinding(
        rule_id="PC-BUN-01",
        category="bundle",
        title="Clean Allowlisted Submission Bundle",
        status=status,
        message=msg,
        file_path=str(out_path),
        evidence=", ".join(item["path"] for item in included[:8]),
        suggestion="Compile once with BibTeX to include the .bbl file if submitting source to arXiv." if not has_bbl else "",
    )
    summary = {
        "bundle_out": str(out_path),
        "dry_run": dry_run,
        "included_count": len(included),
        "excluded_count": len(excluded),
        "included": included,
        "excluded": excluded[:25],
        "has_bbl": has_bbl,
    }
    return finding, summary
