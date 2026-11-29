"""Page splitting: one PNG per PDF page at a fixed raster resolution (200 DPI)."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pypdfium2 as pdfium

from .errors import PreprocessError

DEFAULT_DPI = 200
PDF_USER_UNITS_PER_INCH = 72


class RenderedPage:
    """One rasterised PDF page (HxWx3 uint8) plus its raw text layer."""

    __slots__ = ("page_no", "image", "width_px", "height_px", "text")

    def __init__(self, page_no: int, image, width_px: int, height_px: int, text: str) -> None:
        self.page_no = page_no
        self.image = image
        self.width_px = width_px
        self.height_px = height_px
        self.text = text

    @property
    def has_text_layer(self) -> bool:
        return bool(self.text.strip())

    def __repr__(self) -> str:  # pragma: no cover - debug helper
        return f"RenderedPage(page_no={self.page_no}, size={self.width_px}x{self.height_px})"


def render_pdf(pdf_path: Path, dpi: int = DEFAULT_DPI) -> list[RenderedPage]:
    """Rasterise every PDF page; page numbers start at 1."""
    if not pdf_path.is_file():
        raise PreprocessError(f"pdf not found: {pdf_path.name}", detail={"path": str(pdf_path)})
    scale = dpi / PDF_USER_UNITS_PER_INCH
    pages: list[RenderedPage] = []
    document = pdfium.PdfDocument(str(pdf_path))
    try:
        for index in range(len(document)):
            page = document[index]
            bitmap = page.render(scale=scale)
            pil_image = bitmap.to_pil().convert("RGB")
            image = np.array(pil_image)
            try:
                text = page.get_textpage().get_text_range() or ""
            except Exception:  # noqa: BLE001 - scanned page without text layer
                text = ""
            pages.append(
                RenderedPage(
                    page_no=index + 1,
                    image=image,
                    width_px=int(image.shape[1]),
                    height_px=int(image.shape[0]),
                    text=text,
                )
            )
            page.close()
    finally:
        document.close()
    return pages