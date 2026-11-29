"""A CLI-compatible stand-in for the local ``soffice`` binary (test fixture).

``LibreOfficeConverter`` builds an argv and runs it as a subprocess. This script
accepts exactly that argv (--headless --norestore --invisible
-env:UserInstallation=... --convert-to pdf:writer_pdf_Export --outdir DIR FILE)
and writes a real multi-page PDF, so the production converter class is exercised
end to end: argument construction, subprocess launch, exit-code handling and
output discovery all run for real. It never contacts the network.

Faults are injected through the environment so the error paths can be tested:

    FAKE_SOFFICE_EXIT=3      exit with that status without writing a PDF
    FAKE_SOFFICE_SLEEP=30    sleep that many seconds, to trigger the timeout
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

FLAGS_WITH_VALUE = {"--convert-to", "--outdir"}


def parse_argv(argv: list[str]) -> tuple[list[str], str | None, str | None]:
    """Return (sources, outdir, convert_to) from a soffice-style argv."""
    sources: list[str] = []
    outdir: str | None = None
    convert_to: str | None = None
    index = 0
    while index < len(argv):
        token = argv[index]
        if token in FLAGS_WITH_VALUE:
            value = argv[index + 1] if index + 1 < len(argv) else ""
            if token == "--outdir":
                outdir = value
            else:
                convert_to = value
            index += 2
            continue
        if token.startswith("-env:UserInstallation="):
            index += 1
            continue
        if token.startswith("--"):
            index += 1
            continue
        sources.append(token)
        index += 1
    return sources, outdir, convert_to


def write_pdf(source: Path, target: Path) -> None:
    """Render the DOCX body as one PDF page per explicit page break."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from docx import Document
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    from app.contracts.preprocess.stub_convert import _iter_page_paragraphs, _register_font

    document = Document(str(source))
    pages = _iter_page_paragraphs(document)
    font = _register_font()
    sheet = canvas.Canvas(str(target), pagesize=A4)
    for index, paragraphs in enumerate(pages, start=1):
        sheet.setFont(font, 11)
        y = A4[1] - 72
        for line_no, text in enumerate(paragraphs):
            sheet.setFont(font, 15 if line_no == 0 else 11)
            sheet.drawString(64, y, text[:42])
            y -= 26 if line_no == 0 else 21
            if y < 80:
                break
        sheet.setFont(font, 9)
        sheet.drawString(64, 56, f"page {index} / {len(pages)}")
        sheet.showPage()
    sheet.save()


def main(argv: list[str]) -> int:
    delay = os.environ.get("FAKE_SOFFICE_SLEEP")
    if delay:
        time.sleep(float(delay))
    forced_exit = os.environ.get("FAKE_SOFFICE_EXIT")
    if forced_exit:
        print("forced failure", file=sys.stderr)
        return int(forced_exit)

    sources, outdir, convert_to = parse_argv(argv)
    if not sources or not outdir or convert_to != "pdf:writer_pdf_Export":
        print(f"unexpected argv: {argv}", file=sys.stderr)
        return 2
    destination = Path(outdir)
    destination.mkdir(parents=True, exist_ok=True)
    for raw in sources:
        source = Path(raw)
        target = destination / (source.stem + ".pdf")
        write_pdf(source, target)
        print(f"convert {source.name} -> {target.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
