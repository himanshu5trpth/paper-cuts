"""Compile-check must report fresh products only and leave the original tree intact."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "paper-cuts" / "scripts"))
import papercut


class CompileCheckTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.source = Path(temp.name) / "paper.tex"
        self.source.write_text(r"\documentclass{article}", encoding="utf-8")
        self.source.with_suffix(".log").write_text("! Stale error", encoding="utf-8")
        self.source.with_suffix(".pdf").write_bytes(b"old build")

    def test_missing_compiler_and_dry_run_do_not_use_old_products(self):
        for executable, dry_run in [(None, False), ("pdflatex", True)]:
            with self.subTest(dry_run=dry_run), patch("papercut.shutil.which", return_value=executable), \
                    patch("papercut.subprocess.run") as run:
                report = papercut._compile_check(self.source, "neurips-2026", dry_run)
                self.assertEqual(report.findings[0].status, "NOT_RUN")
                self.assertEqual(report.verdict, "Compile Not Run")
                self.assertFalse(report.pdf_path)
                run.assert_not_called()

    def make_symlink(self, link, target):
        try:
            link.symlink_to(target, target_is_directory=target.is_dir())
        except OSError as exc:
            if getattr(exc, "winerror", None) == 1314:
                self.skipTest("Windows account cannot create symlinks")
            raise

    def test_compile_rejects_symlink_root_before_running_pdflatex(self):
        alias = self.source.with_name("main.tex")
        self.make_symlink(alias, self.source)
        with patch("papercut.shutil.which", return_value="pdflatex"), patch("papercut.subprocess.run") as run:
            with self.assertRaisesRegex(ValueError, r"symlink.*main\.tex"):
                papercut._compile_check(alias, None, False)
            run.assert_not_called()

    def test_compile_rejects_symlinks_in_referenced_input_paths_only(self):
        chapter = self.source.parent / "text" / "chapter.tex"
        chapter.parent.mkdir()
        chapter.write_text("Chapter", encoding="utf-8")
        self.make_symlink(self.source.parent / "alias.tex", chapter)
        self.make_symlink(self.source.parent / "chapters", chapter.parent)
        for name, link in [("alias", "alias.tex"), ("chapters/chapter", "chapters")]:
            self.source.write_text(r"\input{" + name + "}", encoding="utf-8")
            with self.subTest(name=name), patch("papercut.shutil.which", return_value="pdflatex"), \
                    patch("papercut.subprocess.run") as run:
                with self.assertRaisesRegex(ValueError, "symlink.*" + link):
                    papercut._compile_check(self.source, None, False)
                run.assert_not_called()
                self.assertIn(chapter, papercut.inspect_tex_tree(self.source).tex_files)

    def test_failed_build_includes_new_error_but_never_uses_a_partial_pdf(self):
        def fail(args, cwd, **kwargs):
            self.assertNotEqual(cwd, self.source.parent)
            self.assertIn("-no-shell-escape", args)
            self.assertIn("-no-parse-first-line", args)
            self.assertFalse((cwd / "paper.log").exists())
            self.assertFalse((cwd / "paper.pdf").exists())
            self.assertEqual((cwd / "paper.tex").read_bytes(), self.source.read_bytes())
            out = cwd / next(x.partition("=")[2] for x in args if x.startswith("-output-directory="))
            (out / "paper.log").write_text("! Missing trusted fixture input.", encoding="utf-8")
            (out / "paper.pdf").write_bytes(b"partial build")
            return papercut.subprocess.CompletedProcess(args, 1)

        with patch("papercut.shutil.which", return_value="pdflatex"), \
                patch("papercut.subprocess.run", side_effect=fail):
            report = papercut._compile_check(self.source, None, False)
        self.assertEqual(report.findings[0].status, "FAIL")
        self.assertIn("Missing trusted fixture input", report.findings[0].evidence)
        self.assertIsNone(report.pdf_path)
        self.assertIn("Missing trusted fixture input", papercut.render_html_dossier(report))
        self.assertEqual(self.source.with_suffix(".pdf").read_bytes(), b"old build")
        self.assertEqual(self.source.with_suffix(".log").read_text(), "! Stale error")

    def test_success_uses_new_pdf_and_log_and_keeps_named_manuscript_inputs(self):
        chapter = self.source.parent / "chapters" / "one.tex"
        chapter.parent.mkdir()
        chapter.write_text(r"\vspace{-1pt}\cite{Exampl2020} writer@fixture.invalid", encoding="utf-8")
        (self.source.parent / "refs.bib").write_text("@article{Example2020, title={Example}}", encoding="utf-8")
        self.source.write_text(r"\include{chapters/one}", encoding="utf-8")
        real_run = papercut.subprocess.run
        calls = []
        reference_pdf = Path(__file__).resolve().parents[1] / "examples" / "deadline-panic-paper" / "submission_clean.pdf"

        def compile_or_run(args, **kwargs):
            if args[0] != "fake-pdflatex":
                return real_run(args, **kwargs)
            work = kwargs["cwd"]
            out = work / next(x.partition("=")[2] for x in args if x.startswith("-output-directory="))
            self.assertTrue((out / "chapters").is_dir())
            calls.append(work)
            (out / "paper.pdf").write_bytes(reference_pdf.read_bytes())
            (out / "paper.log").write_text(r"Overfull \hbox (2.0pt too wide) in paragraph", encoding="utf-8")
            return papercut.subprocess.CompletedProcess(args, 0)

        with patch("papercut.shutil.which", return_value="fake-pdflatex"), \
                patch("papercut.subprocess.run", side_effect=compile_or_run):
            report = papercut._compile_check(self.source, None, False)
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0], calls[1])
        self.assertFalse(calls[0].exists())
        self.assertEqual(report.findings[0].status, "PASS")
        self.assertGreater(report.pdf_summary["page_count"], 0)
        self.assertEqual(report.tex_summary["overfull_boxes"][0]["overflow_pt"], 2.0)
        self.assertIn("2.00pt", papercut.render_html_dossier(report))
        paths = [entry["file"] for entry in (
            *report.tex_summary["margin_hacks"], *report.fix_suggestions, *report.blind_summary["tex_leaks"]
        )]
        self.assertTrue(report.tex_summary["margin_hacks"])
        self.assertTrue(report.fix_suggestions)
        self.assertTrue(report.blind_summary["tex_leaks"])
        self.assertIn(str(chapter), paths)
        self.assertTrue(all(Path(p).is_file() and Path(p).is_relative_to(self.source.parent) for p in paths))

    def test_second_pass_must_not_reuse_first_pass_products(self):
        for outcome in (1, 0, PermissionError(13, "Permission denied"), papercut.subprocess.TimeoutExpired("pdflatex", 60)):
            calls = []

            def compile_twice(args, cwd, **kwargs):
                out = cwd / next(x.partition("=")[2] for x in args if x.startswith("-output-directory="))
                calls.append(1)
                if len(calls) == 1:
                    (out / "paper.pdf").write_bytes(b"first-pass output")
                    (out / "paper.log").write_text("! first-pass only", encoding="utf-8")
                    return papercut.subprocess.CompletedProcess(args, 0)
                if isinstance(outcome, Exception):
                    raise outcome
                return papercut.subprocess.CompletedProcess(args, outcome)

            with self.subTest(outcome=outcome), patch("papercut.shutil.which", return_value="pdflatex"), \
                    patch("papercut.subprocess.run", side_effect=compile_twice):
                report = papercut._compile_check(self.source, None, False)
                self.assertEqual(report.findings[0].status, "FAIL")
                self.assertFalse(report.findings[0].evidence)
                self.assertIsNone(report.pdf_path)
