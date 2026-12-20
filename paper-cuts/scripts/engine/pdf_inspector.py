"""Pure-Python binary PDF preflight inspector with optional pypdf/fitz/poppler enhancement."""

from __future__ import annotations

import importlib.util
import re
import shutil
import subprocess
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from engine.models import PreflightFinding, VenueProfile

HAS_PYPDF = importlib.util.find_spec("pypdf") is not None
HAS_FITZ = importlib.util.find_spec("fitz") is not None
PDFINFO_BIN = shutil.which("pdfinfo")
PDFFONTS_BIN = shutil.which("pdffonts")

OBJ_RE = re.compile(rb"(\d+)\s+(\d+)\s+obj\b(.*?)\bendobj\b", re.DOTALL)
STREAM_SPLIT_RE = re.compile(rb"^(.*?)\bstream\r?\n(.*?)\r?\n?endstream\b", re.DOTALL)
MEDIABOX_RE = re.compile(rb"/MediaBox\s*\[\s*([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s*\]")
PDF_NUMBER = rb"([+-]?(?:\d+(?:\.\d*)?|\.\d+))"
PAGE_RECT_RE = re.compile(rb"\[\s*" + rb"\s+".join([PDF_NUMBER] * 4) + rb"\s*\]")
PAGE_REF_RE = re.compile(rb"(\d+)\s+\d+\s+R\b")
PDF_DICT_SPACE_RE = re.compile(rb"(?:[\x00\t\n\f\r ]|%[^\r\n]*)*")
PDF_DICT_TOKEN_RE = re.compile(
    rb"<<|>>|\[|\]|<[^>]*>|\(|/?[^\x00\t\n\f\r ()<>\[\]{}/%]+|.", re.DOTALL
)
PDF_STRING_MARKER_RE = re.compile(rb"\\.|[()]", re.DOTALL)
PAGES_COUNT_RE = re.compile(rb"/Count\s+(\d+)")
TYPE_PAGES_RE = re.compile(rb"/Type\s*/Pages\b")
TYPE_PAGE_RE = re.compile(rb"/Type\s*/Page(?![A-Za-z0-9_])")
TYPE_FONT_RE = re.compile(rb"/Type\s*/Font\b")
TYPE_FONTDESC_RE = re.compile(rb"/Type\s*/FontDescriptor\b")
SUBTYPE_RE = re.compile(rb"/Subtype\s*/([A-Za-z0-9_+.-]+)")
BASEFONT_RE = re.compile(rb"/BaseFont\s*/([A-Za-z0-9_+,.-]+)")
FONTNAME_RE = re.compile(rb"/FontName\s*/([A-Za-z0-9_+,.-]+)")
FONTDESC_REF_RE = re.compile(rb"/FontDescriptor\s+(\d+)\s+\d+\s+R")
FONTFILE_RE = re.compile(rb"/FontFile(?:2|3)?\b")
CONTENTS_ARR_RE = re.compile(rb"/Contents\s*\[([^\]]+)\]")
CONTENTS_REF_RE = re.compile(rb"/Contents\s+(\d+)\s+\d+\s+R")
INFO_REF_RE = re.compile(rb"/Info\s+(\d+)\s+\d+\s+R")
CATALOG_PAGES_REF_RE = re.compile(rb"/Type\s*/Catalog\b.*?/Pages\s+(\d+)\s+\d+\s+R", re.DOTALL)
TEXT_LIT_RE = re.compile(rb"\((?:\\.|[^\\()])*\)\s*(?:Tj|'|\"|\])", re.DOTALL)
TJ_ARRAY_RE = re.compile(rb"\[(.*?)\]\s*TJ", re.DOTALL)
INNER_LIT_RE = re.compile(rb"\(((?:\\.|[^\\()])*)\)")
XMP_RE = re.compile(rb"<x:xmpmeta\b.*?</x:xmpmeta>", re.DOTALL)


def _decode_pdf_string(raw: bytes) -> str:
    raw = raw.strip()
    if raw.startswith(b"<") and raw.endswith(b">"):
        hex_str = re.sub(rb"\s+", b"", raw[1:-1])
        if len(hex_str) % 2 == 1:
            hex_str += b"0"
        try:
            b = bytes.fromhex(hex_str.decode("ascii"))
            if b.startswith(b"\xfe\xff"):
                return b[2:].decode("utf-16-be", errors="replace").strip("\x00")
            return b.decode("latin-1", errors="replace").strip("\x00")
        except ValueError:
            return ""
    if raw.startswith(b"(") and raw.endswith(b")"):
        inner = raw[1:-1]
        inner = inner.replace(b"\\(", b"(").replace(b"\\)", b")").replace(b"\\\\", b"\\")
        if inner.startswith(b"\xfe\xff"):
            return inner[2:].decode("utf-16-be", errors="replace").strip("\x00")
        return inner.decode("latin-1", errors="replace").strip("\x00")
    return raw.decode("latin-1", errors="replace")


def _extract_dict_string_field(body: bytes, field_name: bytes) -> str:
    m = re.search(
        rb"/" + field_name + rb"\s*(\((?:\\.|[^\\()])*\)|<[0-9A-Fa-f\s]+>)",
        body,
        re.DOTALL,
    )
    if not m:
        return ""
    return _decode_pdf_string(m.group(1)).strip()


def _decompress_stream(dict_bytes: bytes, stream_bytes: bytes) -> bytes:
    if b"/FlateDecode" in dict_bytes or b"/Fl" in dict_bytes:
        try:
            return zlib.decompress(stream_bytes)
        except zlib.error:
            try:
                return zlib.decompress(stream_bytes, -zlib.MAX_WBITS)
            except zlib.error:
                return stream_bytes
    return stream_bytes


def _extract_visible_text_chars(content_bytes: bytes) -> int:
    total = 0
    for m in INNER_LIT_RE.finditer(content_bytes):
        txt = _decode_pdf_string(b"(" + m.group(1) + b")")
        cleaned = re.sub(r"\s+", "", txt)
        total += len(cleaned)
    return total


PdfBox = tuple[float, float, float, float]


@dataclass
class PdfPageBoxes:
    object_id: int
    media: PdfBox | None
    crop: PdfBox | None
    trim: PdfBox | None


@dataclass
class PdfInspectionResult:
    pdf_path: Path
    valid_pdf: bool = False
    backend: str = "pure-python"
    page_count: int = 0
    mediaboxes_pt: list[tuple[float, float]] = field(default_factory=list)
    fonts: list[dict[str, Any]] = field(default_factory=list)
    type3_fonts: list[str] = field(default_factory=list)
    unembedded_fonts: list[str] = field(default_factory=list)
    page_char_counts: list[int] = field(default_factory=list)
    nearly_empty_pages: list[int] = field(default_factory=list)
    metadata: dict[str, str] = field(default_factory=dict)
    xmp_metadata: dict[str, str] = field(default_factory=dict)
    metadata_leaks: list[str] = field(default_factory=list)
    parse_errors: list[str] = field(default_factory=list)
    page_boxes_pt: list[PdfPageBoxes] = field(default_factory=list)


def _parse_objstm(dict_bytes: bytes, raw_stream: bytes, objects: dict[int, tuple[bytes, bytes]]) -> None:
    data = _decompress_stream(dict_bytes, raw_stream)
    m_n = re.search(rb"/N\s+(\d+)", dict_bytes)
    m_first = re.search(rb"/First\s+(\d+)", dict_bytes)
    if not m_n or not m_first:
        return
    n = int(m_n.group(1))
    first = int(m_first.group(1))
    header = data[:first].decode("latin-1", errors="replace").split()
    if len(header) < 2 * n:
        return
    pairs: list[tuple[int, int]] = []
    for i in range(n):
        try:
            oid = int(header[2 * i])
            off = int(header[2 * i + 1])
            pairs.append((oid, first + off))
        except ValueError:
            continue
    for idx, (oid, start) in enumerate(pairs):
        end = pairs[idx + 1][1] if idx + 1 < len(pairs) else len(data)
        objects.setdefault(oid, (data[start:end], b""))


def _read_pdf_dict_token(body: bytes, offset: int) -> tuple[bytes, int]:
    start = PDF_DICT_SPACE_RE.match(body, offset).end()
    match = PDF_DICT_TOKEN_RE.match(body, start)
    if not match:
        return b"", len(body)

    token = match.group()
    end = match.end()
    if token == b"(":
        depth = 1
        for marker in PDF_STRING_MARKER_RE.finditer(body, end):
            if marker.group() == b"(":
                depth += 1
            elif marker.group() == b")":
                depth -= 1
                if depth == 0:
                    return token, marker.end()
        return token, len(body)
    return token, end


def _page_dict_entries(body: bytes) -> dict[bytes, int]:
    """Find top-level value offsets without treating nested names as page keys."""
    entries: dict[bytes, int] = {}
    token, pos = _read_pdf_dict_token(body, 0)
    if token != b"<<":
        return entries

    while pos < len(body):
        key, pos = _read_pdf_dict_token(body, pos)
        if not key.startswith(b"/"):
            break
        value_start = PDF_DICT_SPACE_RE.match(body, pos).end()
        entries[key] = value_start
        value_token, pos = _read_pdf_dict_token(body, value_start)
        if value_token in (b"<<", b"["):
            depth = 1
            while depth and pos < len(body):
                token, pos = _read_pdf_dict_token(body, pos)
                if token in (b"<<", b"["):
                    depth += 1
                elif token in (b">>", b"]"):
                    depth -= 1
        elif value_token.isdigit():
            ref = PAGE_REF_RE.match(body, value_start)
            if ref:
                pos = ref.end()
    return entries


def _find_page_box(
    objects: dict[int, tuple[bytes, bytes]],
    entries_cache: dict[int, dict[bytes, int]],
    page_oid: int,
    name: bytes,
) -> tuple[bool, PdfBox | None]:
    """Return whether a page box is declared and the resolved coordinates, if readable."""
    current = page_oid
    seen: set[int] = set()
    while current not in seen and current in objects:
        seen.add(current)
        body = objects[current][0]
        if current not in entries_cache:
            entries_cache[current] = _page_dict_entries(body)
        entries = entries_cache[current]
        type_offset = entries.get(b"/Type")
        if current != page_oid and (
            type_offset is None or _read_pdf_dict_token(body, type_offset)[0] != b"/Pages"
        ):
            break
        value_offset = entries.get(name)
        if value_offset is not None:
            ref = PAGE_REF_RE.match(body, value_offset)
            if ref:
                target, _ = objects.get(int(ref.group(1)), (b"", b""))
                rect = PAGE_RECT_RE.fullmatch(target.strip())
            else:
                rect = PAGE_RECT_RE.match(body, value_offset)
            if not rect:
                return True, None
            x1, y1, x2, y2 = (float(value) for value in rect.groups())
            return True, (min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2))

        # MediaBox and CropBox inherit through the page tree; TrimBox does not.
        parent_pos = entries.get(b"/Parent")
        if name == b"/TrimBox" or parent_pos is None:
            return False, None
        parent = PAGE_REF_RE.match(body, parent_pos)
        if not parent:
            break
        current = int(parent.group(1))

    # A broken parent chain is not the same as an omitted box.
    return True, None


def inspect_pdf_file(pdf_path: Path) -> PdfInspectionResult:
    """Inspect a PDF file using zero-dependency binary parsing plus optional adapters."""
    path = pdf_path.resolve()
    res = PdfInspectionResult(pdf_path=path)
    if not path.is_file():
        res.parse_errors.append(f"PDF file not found: {path}")
        return res

    raw = path.read_bytes()
    if not raw.lstrip().startswith(b"%PDF-"):
        res.parse_errors.append("File does not start with a %PDF- header.")
        return res
    res.valid_pdf = True

    objects: dict[int, tuple[bytes, bytes]] = {}
    for m in OBJ_RE.finditer(raw):
        oid = int(m.group(1))
        body = m.group(3).strip()
        sm = STREAM_SPLIT_RE.match(body)
        if sm:
            objects[oid] = (sm.group(1), sm.group(2))
        else:
            objects[oid] = (body, b"")

    # Expand compressed /ObjStm streams
    for oid, (dict_b, stream_b) in list(objects.items()):
        if b"/ObjStm" in dict_b and stream_b:
            _parse_objstm(dict_b, stream_b, objects)

    # 1. Page count & page order
    root_pages_oid: int | None = None
    for dict_b, _ in objects.values():
        cm = CATALOG_PAGES_REF_RE.search(dict_b)
        if cm:
            root_pages_oid = int(cm.group(1))
            break

    pages_counts: list[int] = []
    page_oids: list[int] = []
    for oid, (dict_b, _) in sorted(objects.items()):
        if TYPE_PAGES_RE.search(dict_b):
            mc = PAGES_COUNT_RE.search(dict_b)
            if mc:
                c = int(mc.group(1))
                if oid == root_pages_oid:
                    pages_counts.insert(0, c)
                else:
                    pages_counts.append(c)
        elif TYPE_PAGE_RE.search(dict_b):
            page_oids.append(oid)

    if pages_counts:
        res.page_count = pages_counts[0] if root_pages_oid else max(pages_counts)
    else:
        res.page_count = len(page_oids)

    # 2. MediaBox dimensions
    boxes_seen: list[tuple[float, float]] = []
    for dict_b, _ in objects.values():
        for mb in MEDIABOX_RE.finditer(dict_b):
            x1, y1, x2, y2 = (float(mb.group(i)) for i in range(1, 5))
            w_pt = round(abs(x2 - x1), 2)
            h_pt = round(abs(y2 - y1), 2)
            if w_pt > 0 and h_pt > 0 and (w_pt, h_pt) not in boxes_seen:
                boxes_seen.append((w_pt, h_pt))
    res.mediaboxes_pt = boxes_seen

    box_entries: dict[int, dict[bytes, int]] = {}
    for oid in page_oids:
        _, media = _find_page_box(objects, box_entries, oid, b"/MediaBox")
        has_crop, crop = _find_page_box(objects, box_entries, oid, b"/CropBox")
        if not has_crop:
            crop = media
        has_trim, trim = _find_page_box(objects, box_entries, oid, b"/TrimBox")
        if not has_trim:
            trim = crop
        res.page_boxes_pt.append(PdfPageBoxes(oid, media, crop, trim))

    # 3. Fonts & FontDescriptors
    descriptors: dict[int, dict[str, Any]] = {}
    for oid, (dict_b, _) in objects.items():
        if TYPE_FONTDESC_RE.search(dict_b):
            fn = FONTNAME_RE.search(dict_b)
            descriptors[oid] = {
                "name": fn.group(1).decode("latin-1", errors="replace") if fn else f"FontDesc#{oid}",
                "embedded": bool(FONTFILE_RE.search(dict_b)),
            }

    for oid, (dict_b, _) in sorted(objects.items()):
        if TYPE_FONT_RE.search(dict_b) or (SUBTYPE_RE.search(dict_b) and BASEFONT_RE.search(dict_b)):
            st_m = SUBTYPE_RE.search(dict_b)
            bf_m = BASEFONT_RE.search(dict_b)
            subtype = st_m.group(1).decode("latin-1", errors="replace") if st_m else "Unknown"
            basefont = bf_m.group(1).decode("latin-1", errors="replace") if bf_m else f"Font#{oid}"
            fd_m = FONTDESC_REF_RE.search(dict_b)
            embedded: bool | None = None
            if subtype == "Type3":
                embedded = True
                if basefont not in res.type3_fonts:
                    res.type3_fonts.append(basefont)
            elif fd_m:
                fd_info = descriptors.get(int(fd_m.group(1)))
                if fd_info is not None:
                    embedded = fd_info["embedded"]
            elif subtype in {"Type1", "TrueType", "MMType1"}:
                embedded = False
            elif subtype == "Type0":
                # CID fonts carry embedding on descendant FontDescriptor; if any descriptor is unembedded we also check below
                embedded = True

            if embedded is False and basefont not in res.unembedded_fonts:
                res.unembedded_fonts.append(basefont)

            res.fonts.append(
                {
                    "name": basefont,
                    "subtype": subtype,
                    "embedded": embedded,
                }
            )

    for fd_info in descriptors.values():
        if not fd_info["embedded"] and fd_info["name"] not in res.unembedded_fonts:
            res.unembedded_fonts.append(fd_info["name"])

    # 4. Page content stream char counts & overflow-page detection
    for p_oid in page_oids:
        dict_b, _ = objects[p_oid]
        content_oids: list[int] = []
        arr_m = CONTENTS_ARR_RE.search(dict_b)
        if arr_m:
            content_oids = [int(x) for x in re.findall(rb"(\d+)\s+\d+\s+R", arr_m.group(1))]
        else:
            ref_m = CONTENTS_REF_RE.search(dict_b)
            if ref_m:
                content_oids = [int(ref_m.group(1))]
        chars = 0
        for c_oid in content_oids:
            c_obj = objects.get(c_oid)
            if not c_obj:
                continue
            c_dict, c_stream = c_obj
            decomp = _decompress_stream(c_dict, c_stream)
            chars += _extract_visible_text_chars(decomp)
        res.page_char_counts.append(chars)

    if len(res.page_char_counts) >= 2:
        earlier = sorted(res.page_char_counts[:-1])
        median_earlier = earlier[len(earlier) // 2]
        last_chars = res.page_char_counts[-1]
        if last_chars < 150 and (median_earlier >= 300 or last_chars < 80):
            res.nearly_empty_pages.append(len(res.page_char_counts))

    # 5. /Info dictionary & XMP metadata leaks
    info_dicts: list[bytes] = []
    for dict_b, _ in objects.values():
        im = INFO_REF_RE.search(dict_b)
        if im and int(im.group(1)) in objects:
            info_dicts.append(objects[int(im.group(1))][0])
    if not info_dicts:
        for dict_b, _ in objects.values():
            if any(k in dict_b for k in (b"/Author", b"/Creator", b"/Producer", b"/Title")):
                info_dicts.append(dict_b)

    for idict in info_dicts:
        for key in ("Author", "Creator", "Producer", "Title", "Subject", "Keywords"):
            val = _extract_dict_string_field(idict, key.encode("ascii"))
            if val and key not in res.metadata:
                res.metadata[key] = val

    # Scan XMP XML packets (raw or inside /Metadata stream)
    xmp_blobs: list[bytes] = [m.group(0) for m in XMP_RE.finditer(raw)]
    for dict_b, stream_b in objects.values():
        if b"/Metadata" in dict_b and stream_b:
            dec = _decompress_stream(dict_b, stream_b)
            for m in XMP_RE.finditer(dec):
                xmp_blobs.append(m.group(0))
    for blob in xmp_blobs:
        txt = blob.decode("utf-8", errors="replace")
        for tag, label in (
            ("dc:creator", "XMP dc:creator"),
            ("pdf:Author", "XMP pdf:Author"),
            ("xmp:CreatorTool", "XMP CreatorTool"),
        ):
            m_tag = re.search(rf"<{tag}[^>]*>(.*?)</{tag}>", txt, re.DOTALL | re.IGNORECASE)
            if m_tag:
                cleaned = re.sub(r"<[^>]+>", " ", m_tag.group(1)).strip()
                cleaned = re.sub(r"\s+", " ", cleaned)
                if cleaned:
                    res.xmp_metadata[label] = cleaned

    # Check leaks
    author_val = res.metadata.get("Author", "")
    if author_val and "anonymous" not in author_val.lower():
        res.metadata_leaks.append(f"/Author = {author_val!r}")
    for xk, xv in res.xmp_metadata.items():
        if ("creator" in xk.lower() or "author" in xk.lower()) and "anonymous" not in xv.lower():
            if "CreatorTool" not in xk or re.search(r"[/\\](?:Users|home)[/\\]", xv):
                res.metadata_leaks.append(f"{xk} = {xv!r}")
    for field_key in ("Creator", "Producer", "Title"):
        val = res.metadata.get(field_key, "")
        if val and re.search(r"(?:[A-Za-z]:\\Users\\|/Users/|/home/)", val):
            res.metadata_leaks.append(f"/{field_key} exposes local path: {val!r}")

    # 6. Optional adapters (pdfinfo / pdffonts / pypdf / fitz)
    backends = ["pure-python"]
    if HAS_PYPDF:
        try:
            import pypdf  # type: ignore

            reader = pypdf.PdfReader(str(path))
            if len(reader.pages) > 0:
                res.page_count = len(reader.pages)
            backends.append("pypdf")
        except Exception:
            pass
    elif HAS_FITZ:
        try:
            import fitz  # type: ignore

            doc = fitz.open(str(path))
            if doc.page_count > 0:
                res.page_count = doc.page_count
            backends.append("fitz")
        except Exception:
            pass

    if PDFINFO_BIN:
        try:
            proc = subprocess.run(
                [PDFINFO_BIN, str(path)],
                capture_output=True,
                text=True,
                timeout=8,
                check=False,
            )
            if proc.returncode == 0:
                backends.append("pdfinfo")
                m_p = re.search(r"^Pages:\s*(\d+)", proc.stdout, re.MULTILINE)
                if m_p:
                    res.page_count = int(m_p.group(1))
        except Exception:
            pass

    if PDFFONTS_BIN:
        try:
            proc = subprocess.run(
                [PDFFONTS_BIN, str(path)],
                capture_output=True,
                text=True,
                timeout=8,
                check=False,
            )
            if proc.returncode == 0:
                backends.append("pdffonts")
                for line in proc.stdout.splitlines()[2:]:
                    m_font = re.match(
                        r"^\s*(\S+)\s+(Type\s+1C?|Type\s+3|TrueType|CID\s+TrueType|CID\s+Type\s+0C?|\S+)\s+\S+\s+(yes|no)\s+(yes|no)\s+(yes|no)\b",
                        line,
                        re.IGNORECASE,
                    )
                    if not m_font:
                        continue
                    fname, ftype, emb = m_font.group(1), m_font.group(2), m_font.group(3)
                    if re.fullmatch(r"Type\s+3", ftype, re.IGNORECASE):
                        if fname not in res.type3_fonts:
                            res.type3_fonts.append(fname)
                    if emb.lower() == "no" and fname not in res.unembedded_fonts:
                        res.unembedded_fonts.append(fname)
        except Exception:
            pass

    res.backend = "+".join(backends)
    return res


def evaluate_pdf_findings(
    pdf_res: PdfInspectionResult | None,
    venue: VenueProfile,
    *,
    venue_explicit: bool,
) -> tuple[list[PreflightFinding], list[dict[str, Any]]]:
    """Convert PDF inspection measurements into 5-state findings."""
    findings: list[PreflightFinding] = []
    fix_suggestions: list[dict[str, Any]] = []

    check_page_boxes = venue_explicit and venue.venue_id == "ieee-conf"

    if pdf_res is None:
        rules = [
            ("PC-PAGE-01", "pages", "Main-Body Page Budget"),
            ("PC-PAGE-02", "pages", "Nearly Empty Overflow Page"),
            ("PC-PDF-01", "pdf", "PDF MediaBox Paper Dimensions"),
            ("PC-PDF-02", "pdf", "Type 3 & Font Embedding Check"),
        ]
        if check_page_boxes:
            rules.append(("PC-PDF-03", "pages", "PDF Page Box Consistency"))
        for rule_id, cat, title in rules:
            findings.append(
                PreflightFinding(
                    rule_id=rule_id,
                    category=cat,
                    title=title,
                    status="NOT_RUN",
                    message="No PDF file supplied or auto-discovered; skipped binary PDF check.",
                    suggestion="Pass --pdf path/to/paper.pdf to verify page count, paper size, fonts, and metadata.",
                )
            )
        return findings, fix_suggestions

    if not pdf_res.valid_pdf:
        findings.append(
            PreflightFinding(
                rule_id="PC-PDF-01",
                category="pdf",
                title="PDF File Integrity",
                status="FAIL",
                message="; ".join(pdf_res.parse_errors) or "Invalid PDF file.",
                file_path=str(pdf_res.pdf_path),
            )
        )
        return findings, fix_suggestions

    # PC-PAGE-01: Page budget
    if not venue_explicit or venue.main_body_page_limit is None:
        findings.append(
            PreflightFinding(
                rule_id="PC-PAGE-01",
                category="pages",
                title="Main-Body Page Budget",
                status="UNKNOWN",
                message=(
                    f"PDF has {pdf_res.page_count} page(s), but {venue.venue_id} has no fixed main-body page limit "
                    "(or no --venue was passed)."
                ),
                file_path=str(pdf_res.pdf_path),
                suggestion="Pass --venue (e.g. --venue neurips-2026) to verify against the conference page cap.",
            )
        )
    else:
        limit = venue.main_body_page_limit
        if pdf_res.page_count > limit:
            if venue.references_exempt:
                findings.append(
                    PreflightFinding(
                        rule_id="PC-PAGE-01",
                        category="pages",
                        title="Main-Body Page Budget",
                        status="WARNING",
                        message=(
                            f"PDF has {pdf_res.page_count} total pages vs {limit}-page main-body cap for {venue.venue_id}. "
                            "References/appendix pages are exempt — verify that Section 1..Conclusion fit within page "
                            f"{limit}."
                        ),
                        file_path=str(pdf_res.pdf_path),
                        evidence=f"Total pages={pdf_res.page_count}, main-body cap={limit}, exempt_refs={venue.references_exempt}",
                        suggestion=f"Confirm the References heading begins on or before page {limit + 1} (or page {limit} bottom).",
                    )
                )
            else:
                findings.append(
                    PreflightFinding(
                        rule_id="PC-PAGE-01",
                        category="pages",
                        title="Main-Body Page Budget",
                        status="FAIL",
                        message=f"PDF has {pdf_res.page_count} pages, exceeding the hard {limit}-page limit for {venue.venue_id}.",
                        file_path=str(pdf_res.pdf_path),
                        evidence=f"Total pages={pdf_res.page_count}, hard limit={limit}",
                        suggestion=f"Trim {pdf_res.page_count - limit} page(s) of content or tighten prose without margin hacks.",
                    )
                )
        else:
            findings.append(
                PreflightFinding(
                    rule_id="PC-PAGE-01",
                    category="pages",
                    title="Main-Body Page Budget",
                    status="PASS",
                    message=f"PDF has {pdf_res.page_count} page(s), within {venue.venue_id} limit ({limit} main-body pages).",
                    file_path=str(pdf_res.pdf_path),
                )
            )

    # PC-PAGE-02: Nearly empty overflow page
    if pdf_res.nearly_empty_pages:
        pg = pdf_res.nearly_empty_pages[0]
        chars = pdf_res.page_char_counts[pg - 1]
        over_cap = venue.main_body_page_limit is not None and pdf_res.page_count > venue.main_body_page_limit
        findings.append(
            PreflightFinding(
                rule_id="PC-PAGE-02",
                category="pages",
                title="Nearly Empty Overflow Page",
                status="FAIL" if over_cap else "WARNING",
                message=f"Page {pg} looks like a trailing overflow stub ({chars} visible text chars).",
                file_path=str(pdf_res.pdf_path),
                evidence=f"Per-page text chars: {pdf_res.page_char_counts}",
                suggestion="Tighten an overly tall figure caption or two lines of prose instead of leaving a 3-line orphan page.",
            )
        )
    else:
        findings.append(
            PreflightFinding(
                rule_id="PC-PAGE-02",
                category="pages",
                title="Nearly Empty Overflow Page",
                status="PASS",
                message="No nearly empty trailing overflow pages detected.",
                file_path=str(pdf_res.pdf_path),
                evidence=f"Per-page text chars: {pdf_res.page_char_counts}",
            )
        )

    # PC-PDF-01: MediaBox paper dimensions
    if not pdf_res.mediaboxes_pt:
        findings.append(
            PreflightFinding(
                rule_id="PC-PDF-01",
                category="pdf",
                title="PDF MediaBox Paper Dimensions",
                status="UNKNOWN",
                message="Could not locate /MediaBox dimensions in PDF.",
                file_path=str(pdf_res.pdf_path),
            )
        )
    elif not venue_explicit or venue.page_width_pt is None or venue.page_height_pt is None:
        dims = ", ".join(f"{w}x{h}pt" for w, h in pdf_res.mediaboxes_pt)
        findings.append(
            PreflightFinding(
                rule_id="PC-PDF-01",
                category="pdf",
                title="PDF MediaBox Paper Dimensions",
                status="UNKNOWN",
                message=f"Detected MediaBox {dims}, but {venue.venue_id} has no fixed paper size rule (pass --venue).",
                file_path=str(pdf_res.pdf_path),
            )
        )
    else:
        tol = venue.page_size_tolerance_pt
        mismatches = [
            (w, h)
            for w, h in pdf_res.mediaboxes_pt
            if abs(w - venue.page_width_pt) > tol or abs(h - venue.page_height_pt) > tol
        ]
        if mismatches:
            dims = ", ".join(f"{w}x{h}pt" for w, h in mismatches)
            findings.append(
                PreflightFinding(
                    rule_id="PC-PDF-01",
                    category="pdf",
                    title="PDF MediaBox Paper Dimensions",
                    status="FAIL",
                    message=f"MediaBox {dims} does not match {venue.venue_id} required {venue.page_size_name}.",
                    file_path=str(pdf_res.pdf_path),
                    evidence=f"Expected {venue.page_width_pt}x{venue.page_height_pt}pt (+/- {tol}pt)",
                    suggestion="Recompile with the venue paper size option (e.g. letterpaper vs a4paper).",
                )
            )
        else:
            dims = ", ".join(f"{w}x{h}pt" for w, h in pdf_res.mediaboxes_pt)
            findings.append(
                PreflightFinding(
                    rule_id="PC-PDF-01",
                    category="pdf",
                    title="PDF MediaBox Paper Dimensions",
                    status="PASS",
                    message=f"MediaBox {dims} matches {venue.venue_id} ({venue.page_size_name}).",
                    file_path=str(pdf_res.pdf_path),
                )
            )

    # PC-PDF-02: Type 3 & font embedding
    if pdf_res.type3_fonts or pdf_res.unembedded_fonts:
        parts: list[str] = []
        if pdf_res.type3_fonts:
            parts.append(f"Type 3 fonts: {', '.join(pdf_res.type3_fonts)}")
        if pdf_res.unembedded_fonts:
            parts.append(f"Unembedded fonts: {', '.join(pdf_res.unembedded_fonts)}")
        findings.append(
            PreflightFinding(
                rule_id="PC-PDF-02",
                category="pdf",
                title="Type 3 & Font Embedding Check",
                status="FAIL",
                message="PDF contains Type 3 or unembedded fonts that submission portals reject.",
                file_path=str(pdf_res.pdf_path),
                evidence="; ".join(parts),
                suggestion="Export vector figures with `pdf.fonttype: 42`, avoid bitmap Type 3 PK fonts, and embed all subsets.",
            )
        )
        fix_suggestions.append(
            {
                "id": "fix-matplotlib-fonttype",
                "kind": "pdf-fonttype",
                "file": "figures/*.py",
                "line": None,
                "summary": "Force TrueType Type 42 fonts in Matplotlib exports to eliminate Type 3 fonts",
                "diff": (
                    "--- a/plot.py\n"
                    "+++ b/plot.py\n"
                    "+ import matplotlib as mpl\n"
                    "+ mpl.rcParams['pdf.fonttype'] = 42\n"
                    "+ mpl.rcParams['ps.fonttype'] = 42"
                ),
            }
        )
    elif not pdf_res.fonts:
        findings.append(
            PreflightFinding(
                rule_id="PC-PDF-02",
                category="pdf",
                title="Type 3 & Font Embedding Check",
                status="WARNING",
                message="No explicit font dictionary objects found in PDF stream.",
                file_path=str(pdf_res.pdf_path),
            )
        )
    else:
        findings.append(
            PreflightFinding(
                rule_id="PC-PDF-02",
                category="pdf",
                title="Type 3 & Font Embedding Check",
                status="PASS",
                message=f"All {len(pdf_res.fonts)} detected font object(s) are embedded with zero Type 3 fonts.",
                file_path=str(pdf_res.pdf_path),
            )
        )

    # PC-PDF-03: IEEE-profile advisory only; this is not a PDF eXpress verdict.
    if check_page_boxes:
        mismatches = [
            boxes for boxes in pdf_res.page_boxes_pt
            if boxes.media is not None and boxes.crop is not None and boxes.media != boxes.crop
        ]
        if mismatches:
            status = "WARNING"
            message = "CropBox differs from MediaBox on one or more pages."
            evidence = "; ".join(
                f"Page object {boxes.object_id}: MediaBox={boxes.media}, CropBox={boxes.crop}"
                for boxes in mismatches
            )
        elif (
            not pdf_res.page_boxes_pt
            or len(pdf_res.page_boxes_pt) != pdf_res.page_count
            or any(boxes.media is None or boxes.crop is None for boxes in pdf_res.page_boxes_pt)
        ):
            status = "UNKNOWN"
            message = "Could not compare CropBox and MediaBox on every page."
            evidence = ""
        else:
            status = "PASS"
            message = "CropBox matches MediaBox on all inspected pages."
            evidence = ""
        findings.append(
            PreflightFinding(
                rule_id="PC-PDF-03",
                category="pages",
                title="PDF Page Box Consistency",
                status=status,
                message=message,
                file_path=str(pdf_res.pdf_path),
                evidence=evidence,
                suggestion="Review the page crop and the conference's PDF guidance." if mismatches else "",
            )
        )

    return findings, fix_suggestions
