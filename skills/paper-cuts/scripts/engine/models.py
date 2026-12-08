"""Core data models and 5-state finding taxonomy for Paper Cuts (`papercut`)."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

PROJECT_NAME = "Paper Cuts"
ALIAS = "papercut"
VERSION = "0.1.0"
POLICY_RETRIEVED_DATE = "2026-12-08"

VALID_STATUSES = ("PASS", "FAIL", "WARNING", "NOT_RUN", "UNKNOWN")

DISCLAIMER = (
    "Preflight checks verify technical formatting, citations, PDF integrity, and double-blind "
    "hygiene against dated rules. They never guarantee editorial or peer-review acceptance."
)


@dataclass(frozen=True)
class VenueProfile:
    """Dated, source-cited conference or archive formatting specification."""

    venue_id: str
    name: str
    main_body_page_limit: int | None
    references_exempt: bool | None
    appendix_exempt: bool | None
    double_blind: bool | None
    page_size_name: str
    page_width_pt: float | None
    page_height_pt: float | None
    page_size_tolerance_pt: float
    min_body_font_pt: float | None
    font_family_rule: str
    require_embedded_fonts: bool
    forbid_type3_fonts: bool
    policy_url: str
    retrieved_date: str = POLICY_RETRIEVED_DATE
    notes: str = ""
    is_generic: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class PreflightFinding:
    """Single deterministic check result in the 5-state taxonomy."""

    rule_id: str
    category: str
    title: str
    status: str
    message: str
    file_path: str | None = None
    line: int | None = None
    evidence: str = ""
    suggestion: str = ""
    diff_preview: str = ""

    def __post_init__(self) -> None:
        if self.status not in VALID_STATUSES:
            raise ValueError(f"Invalid finding status {self.status!r}; expected one of {VALID_STATUSES}")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class PaperReport:
    """Complete preflight triage dossier returned across terminal, JSON, MD, and HTML."""

    command: str
    venue: VenueProfile
    venue_explicit: bool
    tex_path: str | None
    pdf_path: str | None
    findings: list[PreflightFinding] = field(default_factory=list)
    tex_summary: dict[str, Any] = field(default_factory=dict)
    pdf_summary: dict[str, Any] = field(default_factory=dict)
    blind_summary: dict[str, Any] = field(default_factory=dict)
    bundle_summary: dict[str, Any] = field(default_factory=dict)
    fix_suggestions: list[dict[str, Any]] = field(default_factory=list)
    verdict: str = "Triage Required"
    verdict_quip: str = ""
    counts: dict[str, int] = field(default_factory=dict)
    timestamp: str = ""
    disclaimer: str = DISCLAIMER

    def compute_counts(self) -> dict[str, int]:
        counts = {status: 0 for status in VALID_STATUSES}
        for finding in self.findings:
            counts[finding.status] = counts.get(finding.status, 0) + 1
        self.counts = counts
        return counts

    def to_dict(self) -> dict[str, Any]:
        if not self.counts:
            self.compute_counts()
        return {
            "tool": PROJECT_NAME,
            "alias": ALIAS,
            "version": VERSION,
            "command": self.command,
            "venue": self.venue.to_dict(),
            "venue_explicit": self.venue_explicit,
            "tex_path": self.tex_path,
            "pdf_path": self.pdf_path,
            "verdict": self.verdict,
            "verdict_quip": self.verdict_quip,
            "counts": self.counts,
            "findings": [f.to_dict() for f in self.findings],
            "tex_summary": self.tex_summary,
            "pdf_summary": self.pdf_summary,
            "blind_summary": self.blind_summary,
            "bundle_summary": self.bundle_summary,
            "fix_suggestions": self.fix_suggestions,
            "timestamp": self.timestamp,
            "disclaimer": self.disclaimer,
        }
