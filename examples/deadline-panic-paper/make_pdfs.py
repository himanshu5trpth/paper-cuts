"""Programmatically generate minimal valid binary PDF fixtures for Paper Cuts."""

from __future__ import annotations

import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def _assemble_pdf(objects: dict[int, bytes], root_oid: int, info_oid: int | None = None) -> bytes:
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: dict[int, int] = {}
    for oid in sorted(objects):
        offsets[oid] = len(out)
        out.extend(f"{oid} 0 obj\n".encode("ascii"))
        out.extend(objects[oid])
        out.extend(b"\nendobj\n")

    xref_pos = len(out)
    max_id = max(objects)
    out.extend(f"xref\n0 {max_id + 1}\n".encode("ascii"))
    out.extend(b"0000000000 65535 f \n")
    for oid in range(1, max_id + 1):
        off = offsets.get(oid, 0)
        flag = b"n" if oid in offsets else b"f"
        out.extend(f"{off:010d} 00000 ".encode("ascii") + flag + b" \n")

    trailer = f"trailer\n<< /Size {max_id + 1} /Root {root_oid} 0 R"
    if info_oid is not None:
        trailer += f" /Info {info_oid} 0 R"
    trailer += f" >>\nstartxref\n{xref_pos}\n%%EOF\n"
    out.extend(trailer.encode("ascii"))
    return bytes(out)


def _page_stream(text: str, *, compress: bool = False) -> bytes:
    lines = [
        "BT",
        "/F1 10 Tf",
        "72 720 Td",
    ]
    for chunk in [text[i : i + 72] for i in range(0, len(text), 72)]:
        safe = chunk.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        lines.append(f"({safe}) Tj")
        lines.append("0 -14 Td")
    lines.append("ET")
    raw_stream = ("\n".join(lines) + "\n").encode("latin-1")
    if compress:
        comp = zlib.compress(raw_stream)
        return f"<< /Length {len(comp)} /Filter /FlateDecode >>\nstream\n".encode("ascii") + comp + b"\nendstream"
    return f"<< /Length {len(raw_stream)} >>\nstream\n".encode("ascii") + raw_stream + b"\nendstream"


def build_pipeline_fig(out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    stream = b"q 0.15 0.35 0.70 rg 20 20 200 100 re f Q\n"
    objs = {
        1: b"<< /Type /Catalog /Pages 2 0 R >>",
        2: b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        3: b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 240 140] /Contents 4 0 R >>",
        4: f"<< /Length {len(stream)} >>\nstream\n".encode("ascii") + stream + b"endstream",
    }
    out_path.write_bytes(_assemble_pdf(objs, root_oid=1))


def build_leaky_pdf(out_path: Path) -> None:
    """10-page US Letter PDF with overflow stub p.10, Type3 + unembedded fonts, and /Author + XMP leaks."""
    objs: dict[int, bytes] = {}
    body_para = (
        "Transformer inference under strict deadline constraints exhibits measurable latency variance "
        "across batch sizes, sequence lengths, and quantization precisions when compiled hastily. "
    ) * 4

    page_ids: list[int] = []
    next_id = 10
    for pg in range(1, 11):
        p_id = next_id
        c_id = next_id + 1
        next_id += 2
        page_ids.append(p_id)
        txt = f"Page {pg}: " + body_para if pg <= 9 else "10 Orphan footnote line."
        objs[c_id] = _page_stream(txt, compress=(pg <= 5))
        objs[p_id] = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 4 0 R /F2 6 0 R >> >> /Contents {c_id} 0 R >>"
        ).encode("ascii")

    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    xmp = (
        b'<?xpacket begin="" id="W5M0MpCehiHzreSzNTczkc9d"?>'
        b"<x:xmpmeta xmlns:x=\"adobe:ns:meta/\"><rdf:RDF xmlns:rdf=\"http://www.w3.org/1999/02/22-rdf-syntax-ns#\">"
        b"<rdf:Description xmlns:dc=\"http://purl.org/dc/elements/1.1/\">"
        b"<dc:creator>Jane Doe</dc:creator>"
        b"</rdf:Description></rdf:RDF></x:xmpmeta><?xpacket end=\"w\"?>"
    )
    objs[1] = b"<< /Type /Catalog /Pages 2 0 R /Metadata 8 0 R >>"
    objs[2] = f"<< /Type /Pages /Kids [{kids}] /Count 10 >>".encode("ascii")
    # Unembedded TrueType/Type1 font (FontDescriptor missing FontFile*)
    objs[4] = b"<< /Type /Font /Subtype /Type1 /BaseFont /NimbusRomNo9L-Regu /FontDescriptor 5 0 R >>"
    objs[5] = b"<< /Type /FontDescriptor /FontName /NimbusRomNo9L-Regu /Flags 32 /FontBBox [-168 -281 1000 924] >>"
    # Type 3 bitmap fallback font
    objs[6] = b"<< /Type /Font /Subtype /Type3 /BaseFont /PKBitmapFallback /FontMatrix [0.001 0 0 0.001 0 0] >>"
    # /Info dictionary with identity + local path leak
    objs[7] = (
        b"<< /Title (Speedrunning Deadlines) /Author (Jane Doe) "
        b"/Creator (C:\\\\Users\\\\janedoe\\\\TeXworks) /Producer (pdfTeX-1.40.25) >>"
    )
    objs[8] = f"<< /Type /Metadata /Subtype /XML /Length {len(xmp)} >>\nstream\n".encode("ascii") + xmp + b"\nendstream"

    out_path.write_bytes(_assemble_pdf(objs, root_oid=1, info_oid=7))


def build_clean_pdf(out_path: Path) -> None:
    """8-page US Letter PDF with embedded font, full pages, zero Type 3, and clean metadata."""
    objs: dict[int, bytes] = {}
    body_para = (
        "All experiments follow deterministic evaluation seeds on public benchmarks with complete "
        "hyperparameter tables and confidence intervals reported in the main section. "
    ) * 4

    page_ids: list[int] = []
    next_id = 10
    for pg in range(1, 9):
        p_id = next_id
        c_id = next_id + 1
        next_id += 2
        page_ids.append(p_id)
        objs[c_id] = _page_stream(f"Page {pg}: " + body_para, compress=True)
        objs[p_id] = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 4 0 R >> >> /Contents {c_id} 0 R >>"
        ).encode("ascii")

    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    dummy_font_bytes = zlib.compress(b"EMBEDDED_FONT_DATA")
    objs[1] = b"<< /Type /Catalog /Pages 2 0 R >>"
    objs[2] = f"<< /Type /Pages /Kids [{kids}] /Count 8 >>".encode("ascii")
    objs[4] = b"<< /Type /Font /Subtype /Type1 /BaseFont /NimbusRomNo9L-Regu /FontDescriptor 5 0 R >>"
    objs[5] = b"<< /Type /FontDescriptor /FontName /NimbusRomNo9L-Regu /Flags 32 /FontFile2 6 0 R >>"
    objs[6] = (
        f"<< /Length {len(dummy_font_bytes)} /Filter /FlateDecode >>\nstream\n".encode("ascii")
        + dummy_font_bytes
        + b"\nendstream"
    )
    objs[7] = b"<< /Title () /Author () /Creator (LaTeX) /Producer (pdfTeX) >>"

    out_path.write_bytes(_assemble_pdf(objs, root_oid=1, info_oid=7))


if __name__ == "__main__":
    build_pipeline_fig(ROOT / "figures" / "pipeline.pdf")
    build_leaky_pdf(ROOT / "submission_leaky.pdf")
    build_clean_pdf(ROOT / "submission_clean.pdf")
    print("Generated pipeline.pdf, submission_leaky.pdf, and submission_clean.pdf")
