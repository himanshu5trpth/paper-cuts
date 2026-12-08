"""Terminal, JSON, Markdown, and offline HTML Camera-Ready Preflight Dossier reporters."""

from __future__ import annotations

import html
import json
from pathlib import Path

from engine.models import ALIAS, PROJECT_NAME, VERSION, PaperReport, PreflightFinding


def _badge_label(status: str) -> str:
    return f"[{status:<7}]"


def render_terminal(report: PaperReport, *, verbose: bool = False, quiet: bool = False) -> str:
    """Render terminal preflight triage report in grumpy program-chair voice."""
    counts = report.compute_counts()
    if quiet:
        return (
            f"{PROJECT_NAME} ({ALIAS}) | {report.venue.venue_id} | {report.verdict} | "
            f"FAIL={counts['FAIL']} WARN={counts['WARNING']} PASS={counts['PASS']} "
            f"UNK={counts['UNKNOWN']} NOT_RUN={counts['NOT_RUN']}\n"
        )

    lines: list[str] = [
        f"=== {PROJECT_NAME} ({ALIAS} v{VERSION}) — Program Chair Red-Pen Triage ===",
        f"Venue      : {report.venue.name} [{report.venue.venue_id}] (rules retrieved {report.venue.retrieved_date})",
        f"Policy URL : {report.venue.policy_url}",
        f"TeX Source : {report.tex_path or '(none)'}",
        f"PDF Target : {report.pdf_path or '(none)'}",
        f"Verdict    : {report.verdict} — {report.verdict_quip}",
        (
            f"Counts     : FAIL={counts['FAIL']}  WARNING={counts['WARNING']}  "
            f"PASS={counts['PASS']}  UNKNOWN={counts['UNKNOWN']}  NOT_RUN={counts['NOT_RUN']}"
        ),
        "",
    ]

    for f in report.findings:
        if not verbose and f.status == "PASS":
            lines.append(f"  {_badge_label(f.status)} {f.rule_id} {f.title}: {f.message}")
            continue
        loc = ""
        if f.file_path:
            fname = Path(f.file_path).name
            loc = f" ({fname}:{f.line})" if f.line else f" ({fname})"
        lines.append(f"  {_badge_label(f.status)} {f.rule_id} {f.title}{loc}")
        lines.append(f"             {f.message}")
        if verbose and f.evidence:
            lines.append(f"             Evidence  : {f.evidence}")
        if f.suggestion and (f.status in {"FAIL", "WARNING", "UNKNOWN"} or verbose):
            lines.append(f"             Red Pen   : {f.suggestion}")
        if verbose and f.diff_preview:
            lines.append("             Fix Diff  :")
            for dl in f.diff_preview.splitlines():
                lines.append(f"               {dl}")

    if verbose and report.fix_suggestions:
        lines.append("")
        lines.append("--- Non-Destructive Fix Previews (prose & margins untouched) ---")
        for fix in report.fix_suggestions:
            lines.append(f"* {fix['summary']} [{Path(fix['file']).name}]")
            for dl in fix["diff"].splitlines():
                lines.append(f"    {dl}")

    if report.bundle_summary:
        lines.append("")
        lines.append(
            f"Bundle     : {report.bundle_summary['included_count']} included, "
            f"{report.bundle_summary['excluded_count']} excluded -> {report.bundle_summary['bundle_out']}"
        )

    lines.append("")
    lines.append(f"Note: {report.disclaimer}")
    return "\n".join(lines) + "\n"


def render_json(report: PaperReport) -> str:
    """Render deterministic indented JSON output."""
    return json.dumps(report.to_dict(), indent=2) + "\n"


def render_markdown(report: PaperReport) -> str:
    """Render Markdown preflight checklist."""
    counts = report.compute_counts()
    lines = [
        f"# {PROJECT_NAME} Preflight Checklist (`{report.venue.venue_id}`)",
        "",
        f"> **Verdict:** **{report.verdict}** — {report.verdict_quip}",
        "",
        f"- **Venue Policy:** {report.venue.name} (retrieved `{report.venue.retrieved_date}`, {report.venue.policy_url})",
        f"- **TeX:** `{report.tex_path or 'none'}`",
        f"- **PDF:** `{report.pdf_path or 'none'}`",
        (
            f"- **Summary:** `FAIL={counts['FAIL']}`, `WARNING={counts['WARNING']}`, "
            f"`PASS={counts['PASS']}`, `UNKNOWN={counts['UNKNOWN']}`, `NOT_RUN={counts['NOT_RUN']}`"
        ),
        "",
        "| Status | Rule | Check | Details |",
        "| --- | --- | --- | --- |",
    ]
    for f in report.findings:
        msg = f.message.replace("|", "\\|")
        lines.append(f"| `{f.status}` | `{f.rule_id}` | {f.title} | {msg} |")

    if report.fix_suggestions:
        lines.extend(["", "## Suggested Non-Destructive Diffs", ""])
        for fix in report.fix_suggestions:
            lines.append(f"### {fix['summary']}")
            lines.append("```diff")
            lines.append(fix["diff"])
            lines.append("```")

    lines.extend(["", f"*{report.disclaimer}*"])
    return "\n".join(lines) + "\n"


def _build_page_budget_svg(report: PaperReport) -> str:
    pdf_pages = int(report.pdf_summary.get("page_count") or 0)
    limit = report.venue.main_body_page_limit
    empty_pages = report.pdf_summary.get("nearly_empty_pages") or []

    w, h = 440, 150
    bar_x, bar_y, bar_w, bar_h = 24, 62, 392, 26
    if limit and limit > 0:
        max_scale = max(limit + 2, pdf_pages, 1)
        fill_w = min(bar_w, int(bar_w * (pdf_pages / max_scale)))
        cap_x = bar_x + int(bar_w * (limit / max_scale))
        over = pdf_pages > limit
        fill_col = "#ef4444" if over and not report.venue.references_exempt else ("#f59e0b" if over else "#22c55e")
        sub = f"{pdf_pages} PDF page(s) vs {limit}-page main-body cap"
        if empty_pages:
            sub += f" (stub overflow on p.{empty_pages[0]})"
        cap_marker = (
            f'<line x1="{cap_x}" y1="{bar_y - 10}" x2="{cap_x}" y2="{bar_y + bar_h + 10}" '
            f'stroke="#f8fafc" stroke-width="2" stroke-dasharray="4 3" />'
            f'<text x="{cap_x}" y="{bar_y - 15}" fill="#cbd5e1" font-size="11" text-anchor="middle">Limit: {limit}p</text>'
        )
    else:
        fill_w = int(bar_w * 0.45) if pdf_pages else 0
        fill_col = "#64748b"
        sub = f"{pdf_pages} PDF page(s) — venue cap unverified (pass --venue)" if pdf_pages else "No PDF supplied (page count NOT_RUN)"
        cap_marker = ""

    return (
        f'<svg viewBox="0 0 {w} {h}" width="100%" height="{h}" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Page budget gauge">'
        f'<rect x="0" y="0" width="{w}" height="{h}" rx="10" fill="#0f172a" stroke="#334155" />'
        f'<text x="24" y="28" fill="#f8fafc" font-size="13" font-weight="700">Page Budget Gauge</text>'
        f'<rect x="{bar_x}" y="{bar_y}" width="{bar_w}" height="{bar_h}" rx="6" fill="#1e293b" stroke="#475569" />'
        f'<rect x="{bar_x}" y="{bar_y}" width="{fill_w}" height="{bar_h}" rx="6" fill="{fill_col}" />'
        f'{cap_marker}'
        f'<text x="24" y="120" fill="#cbd5e1" font-size="12">{html.escape(sub)}</text>'
        f"</svg>"
    )


def _build_margin_svg(report: PaperReport) -> str:
    boxes = report.pdf_summary.get("mediaboxes_pt") or []
    hacks = report.tex_summary.get("margin_hacks") or []
    w, h = 440, 150
    actual_txt = f"{boxes[0][0]:.0f}x{boxes[0][1]:.0f} pt" if boxes else "N/A"
    if report.venue.page_width_pt and report.venue.page_height_pt:
        exp_txt = f"{report.venue.page_width_pt:.0f}x{report.venue.page_height_pt:.0f} pt ({report.venue.page_size_name.split()[0]})"
    else:
        exp_txt = "Unverified (--venue unset)"
    hack_col = "#ef4444" if hacks else "#22c55e"
    hack_lbl = f"{len(hacks)} margin/vspace hack(s) caught" if hacks else "Margins clean (0 hacks)"
    return (
        f'<svg viewBox="0 0 {w} {h}" width="100%" height="{h}" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="MediaBox and margin schematic">'
        f'<rect x="0" y="0" width="{w}" height="{h}" rx="10" fill="#0f172a" stroke="#334155" />'
        f'<rect x="26" y="20" width="74" height="106" rx="4" fill="#1e293b" stroke="#94a3b8" stroke-width="2" />'
        f'<rect x="36" y="32" width="54" height="82" fill="none" stroke="{hack_col}" stroke-width="2" stroke-dasharray="4 3" />'
        f'<line x1="63" y1="20" x2="63" y2="32" stroke="{hack_col}" stroke-width="2" />'
        f'<text x="122" y="34" fill="#f8fafc" font-size="13" font-weight="700">MediaBox &amp; Margin Blueprint</text>'
        f'<text x="122" y="62" fill="#cbd5e1" font-size="12">PDF MediaBox : {html.escape(actual_txt)}</text>'
        f'<text x="122" y="84" fill="#cbd5e1" font-size="12">Venue Target : {html.escape(exp_txt)}</text>'
        f'<text x="122" y="110" fill="{hack_col}" font-size="12" font-weight="700">{html.escape(hack_lbl)}</text>'
        f"</svg>"
    )


def render_html_dossier(report: PaperReport) -> str:
    """Render single-file offline dark-mode HTML Camera-Ready Preflight Dossier."""
    counts = report.compute_counts()
    page_svg = _build_page_budget_svg(report)
    margin_svg = _build_margin_svg(report)

    status_colors = {
        "FAIL": ("#7f1d1d", "#fca5a5", "#ef4444"),
        "WARNING": ("#78350f", "#fde68a", "#f59e0b"),
        "PASS": ("#14532d", "#86efac", "#22c55e"),
        "UNKNOWN": ("#312e81", "#c7d2fe", "#6366f1"),
        "NOT_RUN": ("#1e293b", "#cbd5e1", "#64748b"),
    }

    rows_html: list[str] = []
    for f in report.findings:
        bg, fg, border = status_colors[f.status]
        loc = ""
        if f.file_path:
            fn = Path(f.file_path).name
            loc = f"{fn}:{f.line}" if f.line else fn
        ev_block = f'<div class="meta"><strong>Evidence:</strong> <code>{html.escape(f.evidence)}</code></div>' if f.evidence else ""
        sug_block = f'<div class="meta"><strong>Red Pen:</strong> {html.escape(f.suggestion)}</div>' if f.suggestion else ""
        diff_block = f'<pre class="diff">{html.escape(f.diff_preview)}</pre>' if f.diff_preview else ""
        rows_html.append(
            f'<article class="finding" data-status="{f.status}" style="border-left:4px solid {border}">'
            f'<div class="f-head">'
            f'<span class="pill" style="background:{bg};color:{fg}">{f.status}</span>'
            f'<span class="rid">{html.escape(f.rule_id)}</span>'
            f'<span class="ftitle">{html.escape(f.title)}</span>'
            f'<span class="floc">{html.escape(loc)}</span>'
            f'</div>'
            f'<p class="fmsg">{html.escape(f.message)}</p>'
            f'{ev_block}{sug_block}{diff_block}'
            f"</article>"
        )

    diffs_html = ""
    if report.fix_suggestions:
        parts = ['<section class="panel"><h2>Non-Destructive Fix Previews</h2>']
        for fix in report.fix_suggestions:
            parts.append(
                f'<div class="fix-card"><div class="fix-title">{html.escape(fix["summary"])}</div>'
                f'<pre class="diff">{html.escape(fix["diff"])}</pre></div>'
            )
        parts.append("</section>")
        diffs_html = "\n".join(parts)

    verdict_color = "#ef4444" if counts["FAIL"] else ("#f59e0b" if counts["WARNING"] or counts["UNKNOWN"] else "#22c55e")

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>{html.escape(PROJECT_NAME)} — Camera-Ready Preflight Dossier</title>
<style>
  :root {{
    color-scheme: dark;
    --bg: #070b14;
    --card: #0f172a;
    --border: #1e293b;
    --text: #e2e8f0;
    --muted: #94a3b8;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    padding: 24px;
    font-family: ui-sans-serif, system-ui, -apple-system, Segoe UI, Roboto, sans-serif;
    background: var(--bg);
    color: var(--text);
    line-height: 1.5;
  }}
  .wrap {{ max-width: 1120px; margin: 0 auto; }}
  header {{
    background: linear-gradient(135deg, #111827, #1e1b4b);
    border: 1px solid #334155;
    border-radius: 14px;
    padding: 20px 24px;
    margin-bottom: 18px;
  }}
  .top-row {{ display: flex; justify-content: space-between; align-items: center; gap: 16px; flex-wrap: wrap; }}
  h1 {{ margin: 0; font-size: 24px; }}
  .quip {{ color: #cbd5e1; margin: 6px 0 10px; font-style: italic; }}
  .verdict-badge {{
    padding: 8px 14px;
    border-radius: 999px;
    font-weight: 700;
    background: #0f172a;
    border: 2px solid {verdict_color};
    color: {verdict_color};
  }}
  .disclaimer {{
    background: #1e293b;
    border-left: 4px solid #f59e0b;
    padding: 10px 14px;
    border-radius: 8px;
    font-size: 13px;
    color: #fde68a;
    margin-bottom: 18px;
  }}
  .grid-2 {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); gap: 16px; margin-bottom: 18px; }}
  .panel {{ background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 16px; margin-bottom: 18px; }}
  .stats {{ display: flex; gap: 10px; flex-wrap: wrap; margin-top: 10px; }}
  .stat {{ background: #0b1120; border: 1px solid #334155; border-radius: 8px; padding: 6px 12px; font-size: 13px; }}
  .toolbar {{ display: flex; gap: 8px; flex-wrap: wrap; align-items: center; margin-bottom: 14px; }}
  button.flt {{
    background: #1e293b; color: #e2e8f0; border: 1px solid #334155;
    border-radius: 8px; padding: 6px 12px; cursor: pointer; font-weight: 600;
  }}
  button.flt.active {{ background: #2563eb; border-color: #60a5fa; color: #fff; }}
  input.search {{
    margin-left: auto; background: #0b1120; color: #e2e8f0; border: 1px solid #334155;
    border-radius: 8px; padding: 6px 12px; min-width: 220px;
  }}
  .finding {{
    background: #0b1120; border: 1px solid #1e293b; border-radius: 10px;
    padding: 14px 16px; margin-bottom: 10px;
  }}
  .f-head {{ display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }}
  .pill {{ padding: 2px 9px; border-radius: 999px; font-size: 12px; font-weight: 700; }}
  .rid {{ font-family: ui-monospace, Consolas, monospace; color: #93c5fd; font-size: 13px; }}
  .ftitle {{ font-weight: 700; }}
  .floc {{ margin-left: auto; font-family: ui-monospace, Consolas, monospace; color: var(--muted); font-size: 12px; }}
  .fmsg {{ margin: 8px 0 4px; }}
  .meta {{ font-size: 13px; color: #cbd5e1; margin-top: 4px; }}
  pre.diff {{
    background: #020617; border: 1px solid #334155; border-radius: 8px;
    padding: 10px; overflow-x: auto; font-size: 12px; color: #a7f3d0; margin: 8px 0 0;
  }}
  .fix-card {{ margin-bottom: 12px; }}
  .fix-title {{ font-weight: 600; margin-bottom: 4px; color: #93c5fd; }}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div class="top-row">
      <div>
        <h1>{html.escape(PROJECT_NAME)} — Camera-Ready Preflight Dossier</h1>
        <div class="quip">"{html.escape(report.verdict_quip)}"</div>
      </div>
      <div class="verdict-badge">{html.escape(report.verdict)}</div>
    </div>
    <div class="stats">
      <div class="stat">Venue: <strong>{html.escape(report.venue.venue_id)}</strong> (retrieved {html.escape(report.venue.retrieved_date)})</div>
      <div class="stat">FAIL: <strong>{counts['FAIL']}</strong></div>
      <div class="stat">WARNING: <strong>{counts['WARNING']}</strong></div>
      <div class="stat">PASS: <strong>{counts['PASS']}</strong></div>
      <div class="stat">UNKNOWN: <strong>{counts['UNKNOWN']}</strong></div>
      <div class="stat">NOT_RUN: <strong>{counts['NOT_RUN']}</strong></div>
    </div>
  </header>

  <div class="disclaimer"><strong>Scope Disclaimer:</strong> {html.escape(report.disclaimer)}</div>

  <div class="grid-2">
    <div class="panel">{page_svg}</div>
    <div class="panel">{margin_svg}</div>
  </div>

  <section class="panel">
    <div class="toolbar">
      <button class="flt active" onclick="filterStatus('ALL', this)">All ({len(report.findings)})</button>
      <button class="flt" onclick="filterStatus('FAIL', this)">FAIL ({counts['FAIL']})</button>
      <button class="flt" onclick="filterStatus('WARNING', this)">WARNING ({counts['WARNING']})</button>
      <button class="flt" onclick="filterStatus('PASS', this)">PASS ({counts['PASS']})</button>
      <button class="flt" onclick="filterStatus('UNKNOWN', this)">UNKNOWN ({counts['UNKNOWN']})</button>
      <button class="flt" onclick="filterStatus('NOT_RUN', this)">NOT_RUN ({counts['NOT_RUN']})</button>
      <input class="search" type="search" placeholder="Filter rule, file, or message..." oninput="filterText(this.value)" />
    </div>
    <div id="findings-list">
      {''.join(rows_html)}
    </div>
  </section>

  {diffs_html}

  <footer class="meta" style="text-align:center; padding-bottom: 20px;">
    Generated by {html.escape(PROJECT_NAME)} ({html.escape(ALIAS)} v{html.escape(VERSION)}) &middot; {html.escape(report.timestamp)}
  </footer>
</div>
<script>
let currentStatus = 'ALL';
let currentQuery = '';
function applyFilters() {{
  document.querySelectorAll('.finding').forEach(el => {{
    const st = el.getAttribute('data-status');
    const txt = el.textContent.toLowerCase();
    const okStatus = currentStatus === 'ALL' || st === currentStatus;
    const okText = !currentQuery || txt.includes(currentQuery);
    el.style.display = (okStatus && okText) ? '' : 'none';
  }});
}}
function filterStatus(status, btn) {{
  currentStatus = status;
  document.querySelectorAll('button.flt').forEach(b => b.classList.remove('active'));
  btn.classList.add('active');
  applyFilters();
}}
function filterText(q) {{
  currentQuery = q.trim().toLowerCase();
  applyFilters();
}}
</script>
</body>
</html>
"""
