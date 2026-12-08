"""Dated, source-cited conference and archive formatting profiles."""

from __future__ import annotations

from engine.models import POLICY_RETRIEVED_DATE, VenueProfile

VENUE_PROFILES: dict[str, VenueProfile] = {
    "generic-latex": VenueProfile(
        venue_id="generic-latex",
        name="Generic LaTeX (No Venue Selected)",
        main_body_page_limit=None,
        references_exempt=None,
        appendix_exempt=None,
        double_blind=None,
        page_size_name="Unverified (pass --venue)",
        page_width_pt=None,
        page_height_pt=None,
        page_size_tolerance_pt=4.0,
        min_body_font_pt=None,
        font_family_rule="Unverified — pass --venue for venue font enforcement",
        require_embedded_fonts=True,
        forbid_type3_fonts=True,
        policy_url="https://www.latex-project.org/",
        retrieved_date=POLICY_RETRIEVED_DATE,
        notes=(
            "Fallback profile when --venue is omitted. Checks universal TeX/PDF hygiene while "
            "marking venue-specific page caps, paper size, and blind rules as UNKNOWN."
        ),
        is_generic=True,
    ),
    "neurips-2026": VenueProfile(
        venue_id="neurips-2026",
        name="NeurIPS 2026 (Conference Track)",
        main_body_page_limit=9,
        references_exempt=True,
        appendix_exempt=True,
        double_blind=True,
        page_size_name="US Letter (612 x 792 pt)",
        page_width_pt=612.0,
        page_height_pt=792.0,
        page_size_tolerance_pt=4.0,
        min_body_font_pt=10.0,
        font_family_rule="10pt Times (neurips_2026.sty); embedded fonts, no Type 3",
        require_embedded_fonts=True,
        forbid_type3_fonts=True,
        policy_url="https://neurips.cc/Conferences/2026/CallForPapers",
        retrieved_date=POLICY_RETRIEVED_DATE,
        notes=(
            "Up to 9 content pages for main body; references, checklist, and appendix do not count "
            "toward the 9-page limit. Strictly double-blind at submission."
        ),
    ),
    "icml-2026": VenueProfile(
        venue_id="icml-2026",
        name="ICML 2026 (Main Conference)",
        main_body_page_limit=8,
        references_exempt=True,
        appendix_exempt=True,
        double_blind=True,
        page_size_name="US Letter (612 x 792 pt)",
        page_width_pt=612.0,
        page_height_pt=792.0,
        page_size_tolerance_pt=4.0,
        min_body_font_pt=10.0,
        font_family_rule="10pt Times (icml2026.sty); embedded fonts, no Type 3",
        require_embedded_fonts=True,
        forbid_type3_fonts=True,
        policy_url="https://icml.cc/Conferences/2026/AuthorInstructions",
        retrieved_date=POLICY_RETRIEVED_DATE,
        notes=(
            "8-page main body limit; Impact Statement, References, and Appendices may appear "
            "beyond page 8. Strictly double-blind during review."
        ),
    ),
    "acl-2026": VenueProfile(
        venue_id="acl-2026",
        name="ACL 2026 / ARR (Long Paper)",
        main_body_page_limit=8,
        references_exempt=True,
        appendix_exempt=True,
        double_blind=True,
        page_size_name="A4 (595.28 x 841.89 pt)",
        page_width_pt=595.28,
        page_height_pt=841.89,
        page_size_tolerance_pt=4.5,
        min_body_font_pt=11.0,
        font_family_rule="11pt Times (acl.sty); A4 two-column, embedded fonts, no Type 3",
        require_embedded_fonts=True,
        forbid_type3_fonts=True,
        policy_url="https://aclrollingreview.org/cfp",
        retrieved_date=POLICY_RETRIEVED_DATE,
        notes=(
            "8-page main body limit on A4 paper (not US Letter!). Mandatory Limitations section, "
            "Ethics Statement, References, and Appendices are exempt from the 8-page limit."
        ),
    ),
    "ieee-conf": VenueProfile(
        venue_id="ieee-conf",
        name="IEEE Conference (Two-Column IEEEtran)",
        main_body_page_limit=8,
        references_exempt=False,
        appendix_exempt=False,
        double_blind=False,
        page_size_name="US Letter (612 x 792 pt)",
        page_width_pt=612.0,
        page_height_pt=792.0,
        page_size_tolerance_pt=4.0,
        min_body_font_pt=10.0,
        font_family_rule="10pt Times (IEEEtran.cls); PDF eXpress requires all fonts embedded, no Type 3",
        require_embedded_fonts=True,
        forbid_type3_fonts=True,
        policy_url="https://www.ieee.org/conferences/publishing/templates.html",
        retrieved_date=POLICY_RETRIEVED_DATE,
        notes=(
            "IEEE conference proceedings typically cap total pages (including references) at 6-8 "
            "pages depending on the CFP. IEEE PDF eXpress rejects unembedded and Type 3 fonts."
        ),
    ),
    "arxiv-source": VenueProfile(
        venue_id="arxiv-source",
        name="arXiv TeX Source Bundle",
        main_body_page_limit=None,
        references_exempt=True,
        appendix_exempt=True,
        double_blind=False,
        page_size_name="US Letter or A4",
        page_width_pt=None,
        page_height_pt=None,
        page_size_tolerance_pt=6.0,
        min_body_font_pt=None,
        font_family_rule="All fonts embedded; include .bbl file and omit .aux/.log/.git",
        require_embedded_fonts=True,
        forbid_type3_fonts=True,
        policy_url="https://info.arxiv.org/help/submit_tex.html",
        retrieved_date=POLICY_RETRIEVED_DATE,
        notes=(
            "No hard page cap. Requires a clean self-contained TeX bundle with generated .bbl "
            "and zero leftover build artifacts or shell-escape commands."
        ),
    ),
}

VENUE_ALIASES: dict[str, str] = {
    "generic": "generic-latex",
    "generic-latex": "generic-latex",
    "neurips": "neurips-2026",
    "neurips2026": "neurips-2026",
    "neurips-2026": "neurips-2026",
    "icml": "icml-2026",
    "icml2026": "icml-2026",
    "icml-2026": "icml-2026",
    "acl": "acl-2026",
    "acl2026": "acl-2026",
    "acl-2026": "acl-2026",
    "arr": "acl-2026",
    "ieee": "ieee-conf",
    "ieee-conf": "ieee-conf",
    "ieeetran": "ieee-conf",
    "arxiv": "arxiv-source",
    "arxiv-source": "arxiv-source",
}


def list_venues() -> list[VenueProfile]:
    """Return all built-in venue profiles in display order."""
    return list(VENUE_PROFILES.values())


def resolve_venue(venue_id: str | None) -> tuple[VenueProfile, bool]:
    """Resolve a venue identifier or alias.

    Returns (profile, venue_explicit). When ``venue_id`` is None or empty,
    falls back to ``generic-latex`` with ``venue_explicit=False`` so callers mark
    venue-specific checks as ``UNKNOWN``.
    """
    if not venue_id or not venue_id.strip():
        return VENUE_PROFILES["generic-latex"], False
    key = venue_id.strip().lower()
    canonical = VENUE_ALIASES.get(key)
    if canonical is None:
        valid = ", ".join(VENUE_PROFILES.keys())
        raise ValueError(f"Unknown venue {venue_id!r}. Supported venues: {valid}")
    return VENUE_PROFILES[canonical], key != "generic" and key != "generic-latex"
