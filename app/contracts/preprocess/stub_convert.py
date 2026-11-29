"""Offline DOCX -> PDF adapter (the documented mock for the LibreOffice edge).

Why it exists: the DOCX -> PDF step needs a LibreOffice runtime, which the order
explicitly allows to be stubbed first ("依赖其他工单的接口时，用接口桩或 mock 先行").
This adapter implements the same ``DocxConverter`` protocol as
``LibreOfficeConverter`` and is selected with ``PREPROCESS_CONVERTER=stub``;
production keeps the LibreOffice path, which is the default.

It is a real, deterministic renderer rather than a canned PDF: it reads the DOCX
with python-docx, splits the body on explicit page breaks, and lays each page out
as an A4 page in a CJK font, so the produced PDF has genuine page count, genuine
text layer and genuine pagination. Everything downstream (rasterising at 200 DPI,
orientation, skew, binarisation, records) therefore runs on real bytes.
"""
from __future__ import annotations

from pathlib import Path

from .errors import ConversionError

PAGE_BREAK_HINT = "w:br"


def _iter_page_paragraphs(document):
    """Yield lists of paragraph texts, one list per DOCX page.

    A paragraph carrying ``<w:br w:type="page"/>`` ends the current page.
    """
    from docx.enum.text import WD_BREAK
    from docx.oxml.ns import qn

    pages: list[list[str]] = [[]]
    for paragraph in document.paragraphs:
        breaks = paragraph._p.findall(".//" + qn("w:br"))
        text = paragraph.text.strip()
        if text:
            pages[-1].append(text)
        if any(br.get(qn("w:type")) == "page" for br in breaks):
            pages.append([])
    while len(pages) > 1 and not pages[-1]:
        pages.pop()
    return pages or [[]]


def _register_font():
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont
    from reportlab.pdfbase.ttfonts import TTFont

    for candidate, name in (
        (r"C:\Windows\Fonts\simhei.ttf", "ClawhuntCJK"),
        (r"/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", "ClawhuntCJK"),
        (r"/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc", "ClawhuntCJK"),
    ):
        if Path(candidate).is_file():
            try:
                pdfmetrics.registerFont(TTFont(name, candidate))
                return name
            except Exception:  # noqa: BLE001 - fall through to the CID font
                continue
    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    return "STSong-Light"


class StubDocxConverter:
    """Deterministic offline converter used by the test suite."""

    def __init__(self, dpi: int = 200) -> None:
        self.dpi = dpi

    def to_pdf(self, source: Path, workdir: Path) -> Path:
        from docx import Document
        from reportlab.lib.pagesizes import A4
        from reportlab.pdfgen import canvas

        try:
            document = Document(str(source))
        except Exception as exc:  # noqa: BLE001 - report as a conversion failure
            raise ConversionError("cannot read DOCX", detail={"reason": str(exc)}) from exc
        pages = _iter_page_paragraphs(document)
        if not pages:
            raise ConversionError("DOCX has no content pages")

        workdir.mkdir(parents=True, exist_ok=True)
        target = workdir / (source.stem + ".pdf")
        font = _register_font()
        sheet = canvas.Canvas(str(target), pagesize=A4)
        for index, paragraphs in enumerate(pages, start=1):
            sheet.setFont(font, 11)
            y = A4[1] - 72
            for line_no, text in enumerate(paragraphs):
                size = 15 if line_no == 0 else 11
                sheet.setFont(font, size)
                sheet.drawString(64, y, text[:42])
                y -= 26 if line_no == 0 else 21
                if y < 80:
                    break
            sheet.setFont(font, 9)
            sheet.drawString(64, 56, f"page {index} / {len(pages)}")
            sheet.showPage()
        sheet.save()
        if not target.is_file():
            raise ConversionError("stub converter produced no PDF")
        return target
