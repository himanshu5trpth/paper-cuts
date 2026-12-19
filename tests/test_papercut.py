"""Comprehensive unit tests for Paper Cuts (`papercut`), zero-dependency core."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
ROOT_DIR = TESTS_DIR.parent

if (ROOT_DIR / "paper-cuts" / "scripts" / "papercut.py").is_file():
    SCRIPTS_DIR = ROOT_DIR / "paper-cuts" / "scripts"
elif (ROOT_DIR / "src" / "papercut.py").is_file():
    SCRIPTS_DIR = ROOT_DIR / "src"
else:
    SCRIPTS_DIR = ROOT_DIR / "skills" / "papercut" / "scripts"

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import papercut  # noqa: E402
from engine.blind_and_bundle import build_submission_bundle, scan_double_blind  # noqa: E402
from engine.models import VALID_STATUSES  # noqa: E402
from engine.pdf_inspector import evaluate_pdf_findings, inspect_pdf_file  # noqa: E402
from engine.tex_inspector import evaluate_tex_findings, inspect_tex_tree  # noqa: E402
from engine.venue_profiles import list_venues, resolve_venue  # noqa: E402

DEMO_DIR = ROOT_DIR / "examples" / "deadline-panic-paper"
LEAKY_PDF = DEMO_DIR / "submission_leaky.pdf"
CLEAN_PDF = DEMO_DIR / "submission_clean.pdf"
MAIN_TEX = DEMO_DIR / "main.tex"


def _write_pdf(path: Path, objects: list[bytes]) -> None:
    """Write a minimal PDF with an actual xref table for all inspector backends."""
    raw = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(raw))
        raw.extend(f"{number} 0 obj\n".encode() + body + b"\nendobj\n")
    xref = len(raw)
    raw.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for offset in offsets:
        raw.extend(f"{offset:010} 00000 n \n".encode())
    raw.extend(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    path.write_bytes(raw)


class PaperCutsTests(unittest.TestCase):
    def test_nested_subfiles_and_multiple_bibliographies(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            chapters = root / "chapters"
            chapters.mkdir()
            main = root / "main.tex"
            main.write_text(
                r"\addbibresource{first.bib, second.bib}" "\n"
                r"\subfile{chapters/intro}\ref{sec:detail}" "\n"
                r"% \subfile{ignored}", encoding="utf-8")
            intro = chapters / "intro.tex"
            intro.write_text(r"\subfile{detail.tex}", encoding="utf-8")
            detail = chapters / "detail.tex"
            detail.write_text(
                r"\label{sec:detail}\cite{first,second,third}" "\n"
                r"\addbibresource{third.bib}\addbibresource{first.bib}",
                encoding="utf-8")
            for folder, key in [(root, "first"), (root, "second"), (chapters, "third")]:
                (folder / f"{key}.bib").write_text(
                    f"@book{{{key}, title={{Example}}}}", encoding="utf-8")

            result = inspect_tex_tree(main)
            self.assertEqual(result.tex_files, [main, intro, detail])
            self.assertFalse(result.missing_includes)
            self.assertEqual(result.labels["sec:detail"], (detail, 1))
            self.assertEqual(result.refs_used, [("sec:detail", main, 2)])
            self.assertEqual(result.bib_files, [root / "first.bib", root / "second.bib", chapters / "third.bib"])
            self.assertEqual(result.bib_keys, {"first", "second", "third"})
            self.assertEqual({key for key, _, _ in result.cites_used}, result.bib_keys)

    def test_venue_profiles_and_generic_fallback(self) -> None:
        venues = list_venues()
        ids = {v.venue_id for v in venues}
        self.assertTrue({"generic-latex", "neurips-2026", "icml-2026", "acl-2026", "ieee-conf", "arxiv-source"} <= ids)
        for v in venues:
            self.assertEqual(v.retrieved_date, "2026-12-08")
            self.assertTrue(v.policy_url.startswith("https://"))

        generic, explicit = resolve_venue(None)
        self.assertEqual(generic.venue_id, "generic-latex")
        self.assertFalse(explicit)

        neurips, explicit_n = resolve_venue("neurips")
        self.assertEqual(neurips.venue_id, "neurips-2026")
        self.assertTrue(explicit_n)
        self.assertEqual(neurips.main_body_page_limit, 9)

    def test_tex_tree_refs_cites_margins_and_log(self) -> None:
        res = inspect_tex_tree(MAIN_TEX)
        names = {p.name for p in res.tex_files}
        self.assertIn("main.tex", names)
        self.assertIn("method.tex", names)
        self.assertEqual(res.bib_keys, {"vaswani2017attention", "devlin2019bert"})
        self.assertTrue(any(k == "vaswani2017atention" for k, _, _ in res.cites_used))
        self.assertEqual(len(res.question_marks), 1)
        self.assertTrue(any(h["kind"] == "negative-vspace" for h in res.margin_hacks))
        self.assertTrue(any(h["kind"] == "addtolength-layout" for h in res.margin_hacks))
        self.assertTrue(any(m["target"] == "figures/nonexistent_chart.png" for m in res.missing_figures))
        self.assertTrue(any(b["overflow_pt"] > 14.0 for b in res.overfull_boxes))

        venue, explicit = resolve_venue("neurips-2026")
        findings, fixes = evaluate_tex_findings(res, venue, venue_explicit=explicit)
        by_id = {f.rule_id: f for f in findings}
        self.assertEqual(by_id["PC-TEX-01"].status, "FAIL")
        self.assertEqual(by_id["PC-REF-01"].status, "FAIL")
        self.assertIn("vaswani2017attention", by_id["PC-REF-01"].evidence)
        self.assertEqual(by_id["PC-REF-02"].status, "FAIL")
        self.assertEqual(by_id["PC-REF-03"].status, "FAIL")
        self.assertEqual(by_id["PC-LAY-01"].status, "FAIL")
        self.assertEqual(by_id["PC-LAY-02"].status, "FAIL")
        self.assertEqual(by_id["PC-LAY-03"].status, "FAIL")
        self.assertTrue(any(fx["kind"] == "cite-typo" for fx in fixes))

    def test_pure_python_pdf_leaky_and_clean(self) -> None:
        leaky = inspect_pdf_file(LEAKY_PDF)
        self.assertTrue(leaky.valid_pdf)
        self.assertEqual(leaky.page_count, 10)
        self.assertIn((612.0, 792.0), leaky.mediaboxes_pt)
        self.assertIn("PKBitmapFallback", leaky.type3_fonts)
        self.assertIn("NimbusRomNo9L-Regu", leaky.unembedded_fonts)
        self.assertIn(10, leaky.nearly_empty_pages)
        self.assertEqual(leaky.metadata.get("Author"), "Jane Doe")
        self.assertEqual(leaky.xmp_metadata.get("XMP dc:creator"), "Jane Doe")
        self.assertGreaterEqual(len(leaky.metadata_leaks), 2)

        # ACL 2026 expects A4, so US Letter MediaBox must FAIL PC-PDF-01
        acl_v, _ = resolve_venue("acl-2026")
        report_acl = papercut._run_pipeline(
            "pages",
            tex_path=None,
            pdf_path=LEAKY_PDF,
            bib_path=None,
            log_path=None,
            venue_id="acl-2026",
            bundle_out=None,
            dry_run=False,
        )
        by_id_acl = {f.rule_id: f for f in report_acl.findings}
        self.assertEqual(by_id_acl["PC-PDF-01"].status, "FAIL")
        self.assertEqual(by_id_acl["PC-PAGE-02"].status, "FAIL")
        self.assertEqual(acl_v.page_size_name.split()[0], "A4")

        # Clean PDF passes NeurIPS 2026 page, MediaBox, and font rules
        clean = inspect_pdf_file(CLEAN_PDF)
        self.assertTrue(clean.valid_pdf)
        self.assertEqual(clean.page_count, 8)
        self.assertEqual(clean.type3_fonts, [])
        self.assertEqual(clean.unembedded_fonts, [])
        self.assertEqual(clean.nearly_empty_pages, [])
        self.assertEqual(clean.metadata_leaks, [])

        report_clean = papercut._run_pipeline(
            "preflight",
            tex_path=None,
            pdf_path=CLEAN_PDF,
            bib_path=None,
            log_path=None,
            venue_id="neurips-2026",
            bundle_out=None,
            dry_run=False,
        )
        by_id_clean = {f.rule_id: f for f in report_clean.findings}
        self.assertEqual(by_id_clean["PC-PAGE-01"].status, "PASS")
        self.assertEqual(by_id_clean["PC-PAGE-02"].status, "PASS")
        self.assertEqual(by_id_clean["PC-PDF-01"].status, "PASS")
        self.assertEqual(by_id_clean["PC-PDF-02"].status, "PASS")
        self.assertEqual(by_id_clean["PC-BLIND-01"].status, "PASS")
        self.assertEqual(by_id_clean["PC-TEX-01"].status, "NOT_RUN")

    def test_pdf_page_boxes_advisory_only_for_ieee(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pdf = Path(tmp) / "cropped.pdf"
            _write_pdf(pdf, [
                b"<< /Type /Catalog /Pages 2 0 R >>",
                b"<< /Type /Pages /Kids [3 0 R 4 0 R] /Count 2 /MediaBox [0 0 612 792] "
                b"/CropBox 5 0 R >>",
                b"<< /Type /Page /Parent 2 0 R /Resources << /Extension << /CropBox [0 0 612 792] >> >> "
                b"/TrimBox [4 4 608 788] >>",
                b"<< /Type /Page /Parent 2 0 R /Resources << >> /CropBox [0 0 612 792] >>",
                b"[2 2 610 790]",
            ])

            result = inspect_pdf_file(pdf)
            first, second = result.page_boxes_pt
            self.assertEqual(first.media, (0, 0, 612, 792))
            self.assertEqual(first.crop, (2, 2, 610, 790))
            self.assertEqual(first.trim, (4, 4, 608, 788))
            self.assertEqual(second.crop, second.media)
            self.assertEqual(second.trim, second.crop)

            report = papercut._run_pipeline(
                "pages", tex_path=None, pdf_path=pdf, bib_path=None, log_path=None,
                venue_id="ieee-conf", bundle_out=None, dry_run=False,
            )
            by_id = {f.rule_id: f for f in report.findings}
            self.assertEqual(by_id["PC-PDF-01"].status, "PASS")
            self.assertEqual(by_id["PC-PDF-03"].status, "WARNING")
            self.assertIn("object 3", by_id["PC-PDF-03"].evidence)
            self.assertNotIn("object 4", by_id["PC-PDF-03"].evidence)

            other, explicit = resolve_venue("neurips-2026")
            findings, _ = evaluate_pdf_findings(result, other, venue_explicit=explicit)
            self.assertNotIn("PC-PDF-03", {f.rule_id for f in findings})

    def test_pdf_page_box_defaults_ignore_unrelated_trim_geometry(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pdf = Path(tmp) / "defaults.pdf"
            _write_pdf(pdf, [
                b"<< /Type /Catalog /Pages 2 0 R >>",
                b"<< /Type /Pages /Kids [3 0 R] /Count 1 /MediaBox [0 0 612 792] "
                b"/TrimBox [2 2 610 790] >>",
                b"<< /Type /Page /Parent 2 0 R /Resources << >> "
                b"/Note (comment (/CropBox [2 2 610 790]) is not a page box) >>",
            ])
            result = inspect_pdf_file(pdf)
            (boxes,) = result.page_boxes_pt
            self.assertEqual(boxes.media, (0, 0, 612, 792))
            self.assertEqual(boxes.crop, boxes.media)
            self.assertEqual(boxes.trim, boxes.crop)
            venue, explicit = resolve_venue("ieee-conf")
            findings, _ = evaluate_pdf_findings(result, venue, venue_explicit=explicit)
            self.assertEqual({f.rule_id: f.status for f in findings}["PC-PDF-03"], "PASS")

    def test_double_blind_scan_never_edits_source(self) -> None:
        before_tex = MAIN_TEX.read_text(encoding="utf-8")
        tex_res = inspect_tex_tree(MAIN_TEX)
        pdf_res = inspect_pdf_file(LEAKY_PDF)
        venue, explicit = resolve_venue("neurips-2026")
        findings, summary, fixes = scan_double_blind(tex_res, pdf_res, venue, venue_explicit=explicit)
        after_tex = MAIN_TEX.read_text(encoding="utf-8")

        self.assertEqual(before_tex, after_tex)
        self.assertEqual(findings[0].status, "FAIL")
        kinds = {x["kind"] for x in summary["tex_leaks"]}
        self.assertTrue({"author-block", "identifying-url", "acknowledgments-section", "camera-ready-flag"} <= kinds)
        self.assertTrue(any(fx["kind"] == "pdf-metadata-strip" for fx in fixes))

    def test_missing_venue_marks_venue_rules_unknown(self) -> None:
        report = papercut._run_pipeline(
            "preflight",
            tex_path=MAIN_TEX,
            pdf_path=LEAKY_PDF,
            bib_path=None,
            log_path=None,
            venue_id=None,
            bundle_out=None,
            dry_run=False,
        )
        self.assertFalse(report.venue_explicit)
        self.assertEqual(report.venue.venue_id, "generic-latex")
        by_id = {f.rule_id: f for f in report.findings}
        self.assertEqual(by_id["PC-PAGE-01"].status, "UNKNOWN")
        self.assertEqual(by_id["PC-PDF-01"].status, "UNKNOWN")
        self.assertEqual(by_id["PC-LAY-03"].status, "UNKNOWN")
        self.assertEqual(by_id["PC-BLIND-01"].status, "UNKNOWN")
        for f in report.findings:
            self.assertIn(f.status, VALID_STATUSES)

    def test_bundle_allowlist_and_dry_run(self) -> None:
        tex_res = inspect_tex_tree(MAIN_TEX)
        with tempfile.TemporaryDirectory() as tmp:
            dry_zip = Path(tmp) / "dry.zip"
            f_dry, sum_dry = build_submission_bundle(tex_res, bundle_out=dry_zip, dry_run=True)
            self.assertFalse(dry_zip.exists())
            self.assertTrue(sum_dry["dry_run"])
            self.assertIn("main.tex", f_dry.evidence)

            real_zip = Path(tmp) / "clean_submission.zip"
            _, sum_real = build_submission_bundle(tex_res, bundle_out=real_zip, dry_run=False)
            self.assertTrue(real_zip.is_file())
            with zipfile.ZipFile(real_zip, "r") as zf:
                archived = set(zf.namelist())
            self.assertEqual(
                archived,
                {"main.tex", "sections/method.tex", "refs.bib", "figures/pipeline.pdf"},
            )
            excluded_paths = {item["path"] for item in sum_real["excluded"]}
            self.assertIn("main.log", excluded_paths)
            self.assertIn("main.aux", excluded_paths)
            self.assertIn("scratch_notes.txt", excluded_paths)

    def test_cli_commands_formats_and_fail_on_error(self) -> None:
        papercut_py = SCRIPTS_DIR / "papercut.py"

        res_ver = subprocess.run([sys.executable, str(papercut_py), "--version"], capture_output=True, text=True, check=False)
        self.assertEqual(res_ver.returncode, 0)
        self.assertIn("Paper Cuts", res_ver.stdout)

        res_doc = subprocess.run([sys.executable, str(papercut_py), "doctor", "--format", "json"], capture_output=True, text=True, check=False)
        self.assertEqual(res_doc.returncode, 0)
        doc_json = json.loads(res_doc.stdout)
        self.assertTrue(doc_json["zero_dependency_core"])

        res_demo = subprocess.run(
            [sys.executable, str(papercut_py), "demo", "--fail-on-error", "--format", "json"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res_demo.returncode, 1)
        demo_json = json.loads(res_demo.stdout)
        self.assertEqual(demo_json["verdict"], "Desk-Reject Magnet")
        self.assertIn("never guarantee", demo_json["disclaimer"])

        with tempfile.TemporaryDirectory() as tmp:
            html_out = Path(tmp) / "dossier.html"
            md_out = Path(tmp) / "check.md"
            cfg_path = Path(tmp) / "cfg.json"
            cfg_path.write_text(json.dumps({"venue": "neurips-2026", "quiet": True}), encoding="utf-8")

            rc_html = papercut.main(["demo", "--format", "html", "--output", str(html_out)])
            self.assertEqual(rc_html, 0)
            html_txt = html_out.read_text(encoding="utf-8")
            self.assertIn("Camera-Ready Preflight Dossier", html_txt)
            self.assertIn("<svg", html_txt)
            self.assertIn("never guarantee", html_txt)

            rc_md = papercut.main(["demo", "--format", "markdown", "--output", str(md_out)])
            self.assertEqual(rc_md, 0)
            self.assertIn("# Paper Cuts Preflight Checklist", md_out.read_text(encoding="utf-8"))

            rc_cfg = papercut.main(["pages", str(CLEAN_PDF), "--config", str(cfg_path), "--fail-on-error"])
            self.assertEqual(rc_cfg, 0)

            rc_host = papercut.main(["install-host", "antigravity", "--workspace", tmp, "--dry-run"])
            self.assertEqual(rc_host, 0)


if __name__ == "__main__":
    unittest.main()
