"""``preprocess(contract_id)`` - the orchestration entry point.

Flow per source document:

1. DOCX -> PDF through the injected ``DocxConverter`` (LibreOffice headless in
   production, a stub in tests); PDF and JPG/PNG sources are used as they are.
2. PDF -> one raster image per page at 200 DPI (pypdfium2); an image source is a
   single-page document.
3. Per page: orientation detection (0/90/180/270) -> skew correction with
   ``cv2.minAreaRect`` applied only above 0.5 degrees -> adaptive binarised copy
   for OCR, with the corrected original kept as the preview image.
4. Rows are upserted into ``doc_contract_page`` keyed by (contract_id, page_no),
   so re-running the same contract never adds a duplicate page.

Budgets: a page slower than ``PAGE_WARN_SECONDS`` (20 s) appends a warning but
still lands; the whole document aborts with ``error_code=preprocess_timeout``
once ``DOCUMENT_BUDGET_SECONDS`` (300 s) is exhausted.
"""
from __future__ import annotations

import hashlib
import logging
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import numpy as np

from PIL import Image
from sqlalchemy.engine import Engine

from .convert import DocxConverter, default_converter
from .db import make_engine
from .errors import PreprocessTimeout, UnsupportedSourceError
from .imaging import adaptive_binarize, to_gray
from .orient import Orientation, correct_orientation
from .records import PageRecord, upsert_pages
from .pages import DEFAULT_DPI, RenderedPage, render_pdf
from .skew import correct_skew
from .storage import LocalObjectStore, ObjectStore, binary_key, encode_png, page_key

logger = logging.getLogger(__name__)

PAGE_WARN_SECONDS = 20.0
DOCUMENT_BUDGET_SECONDS = 300.0
IMAGE_SUFFIXES = (".jpg", ".jpeg", ".png")


@dataclass
class PageOutcome:
    """Diagnostics for one page; mirrors the ``doc_contract_page`` row."""

    page_no: int
    width_px: int
    height_px: int
    rotated_deg: int
    rotation_direction: str
    skew_detected_deg: float
    skew_applied_deg: float
    has_text_layer: bool
    image_key: str
    binary_image_key: str
    elapsed_s: float
    warnings: list[str] = field(default_factory=list)


@dataclass
class PreprocessResult:
    """Return value of :func:`preprocess`."""

    contract_id: str
    page_count: int
    pages: list[PageOutcome]
    warnings: list[str]
    elapsed_s: float
    source_kind: str
    source_sha256: str = ""

    @property
    def png_keys(self) -> list[str]:
        return [page.image_key for page in self.pages]


def _load_image_source(path: Path) -> list[RenderedPage]:
    with Image.open(path) as handle:
        image = np.array(handle.convert("RGB"))
    return [
        RenderedPage(
            page_no=1,
            image=image,
            width_px=int(image.shape[1]),
            height_px=int(image.shape[0]),
            text="",
        )
    ]


def _source_pages(
    source: Path,
    *,
    converter: DocxConverter,
    workdir: Path,
    dpi: int,
) -> tuple[list[RenderedPage], str]:
    suffix = source.suffix.lower()
    if suffix == ".docx":
        pdf_path = converter.to_pdf(source, workdir)
        return render_pdf(pdf_path, dpi=dpi), "docx"
    if suffix == ".pdf":
        return render_pdf(source, dpi=dpi), "pdf"
    if suffix in IMAGE_SUFFIXES:
        return _load_image_source(source), "image"
    raise UnsupportedSourceError(
        f"unsupported source type: {suffix}",
        detail={"supported": [".docx", ".pdf", ".jpg", ".jpeg", ".png"]},
    )


def preprocess(
    contract_id: str,
    source_path: Path | str,
    *,
    engine: Engine | None = None,
    converter: DocxConverter | None = None,
    store: ObjectStore | None = None,
    storage_root: Path | str | None = None,
    dpi: int = DEFAULT_DPI,
    clock: Callable[[], float] = time.monotonic,
    page_warn_seconds: float = PAGE_WARN_SECONDS,
    document_budget_seconds: float = DOCUMENT_BUDGET_SECONDS,
    org_id: str | None = None,
    site_id: str | None = None,
    created_by: str | None = None,
) -> PreprocessResult:
    """Preprocess one contract and return the page diagnostics.

    Idempotent: calling it twice with the same ``contract_id`` and source leaves
    exactly ``page_count`` live rows in ``doc_contract_page``.
    """
    started = clock()
    source = Path(source_path)
    if not source.is_file():
        raise UnsupportedSourceError("source file missing", detail={"filename": source.name})
    engine = engine or make_engine()
    converter = converter or default_converter()
    root = Path(storage_root) if storage_root else Path("var") / "page-images"
    if store is None:
        store = LocalObjectStore(root)
    workdir = root / "work" / contract_id
    workdir.mkdir(parents=True, exist_ok=True)

    source_digest = hashlib.sha256(source.read_bytes()).hexdigest()
    rendered, kind = _source_pages(source, converter=converter, workdir=workdir, dpi=dpi)

    outcomes: list[PageOutcome] = []
    records: list[PageRecord] = []
    document_warnings: list[str] = []

    for page in rendered:
        if clock() - started > document_budget_seconds:
            raise PreprocessTimeout(
                "document exceeded the preprocessing budget",
                detail={
                    "contract_id": contract_id,
                    "budget_seconds": document_budget_seconds,
                    "pages_done": len(outcomes),
                    "pages_total": len(rendered),
                },
            )
        page_started = clock()
        warnings: list[str] = []

        orient: Orientation
        upright, orient = correct_orientation(page.image)
        oriented = to_gray(upright)
        corrected, detected_deg, applied_deg = correct_skew(oriented)
        binary = adaptive_binarize(corrected)

        image_key = page_key(contract_id, page.page_no)
        binary_image_key = binary_key(contract_id, page.page_no)
        store.put(image_key, encode_png(corrected))
        store.put(binary_image_key, encode_png(binary))

        elapsed = clock() - page_started
        if elapsed > page_warn_seconds:
            message = (
                f"page {page.page_no} took {elapsed:.1f}s "
                f"(threshold {page_warn_seconds:.0f}s)"
            )
            warnings.append(message)
            document_warnings.append(message)
            logger.warning(message)

        height_px, width_px = corrected.shape[:2]
        outcome = PageOutcome(
            page_no=page.page_no,
            width_px=int(width_px),
            height_px=int(height_px),
            rotated_deg=orient.rotated_deg,
            rotation_direction=orient.rotation_direction,
            skew_detected_deg=float(detected_deg),
            skew_applied_deg=float(applied_deg),
            has_text_layer=page.has_text_layer,
            image_key=image_key,
            binary_image_key=binary_image_key,
            elapsed_s=elapsed,
            warnings=warnings,
        )
        outcomes.append(outcome)
        records.append(
            PageRecord(
                contract_id=contract_id,
                source_sha256=source_digest,
                page_no=page.page_no,
                width_px=outcome.width_px,
                height_px=outcome.height_px,
                image_key=image_key,
                binary_image_key=binary_image_key,
                rotated_deg=outcome.rotated_deg,
                rotation_direction=outcome.rotation_direction,
                skew_detected_deg=outcome.skew_detected_deg,
                skew_applied_deg=outcome.skew_applied_deg,
                has_text_layer=outcome.has_text_layer,
            )
        )

    upsert_pages(
        engine,
        contract_id,
        records,
        org_id=org_id,
        site_id=site_id,
        created_by=created_by,
    )

    total = clock() - started
    if total > document_budget_seconds:
        raise PreprocessTimeout(
            "document exceeded the preprocessing budget",
            detail={"contract_id": contract_id, "budget_seconds": document_budget_seconds},
        )

    return PreprocessResult(
        contract_id=contract_id,
        page_count=len(outcomes),
        pages=outcomes,
        warnings=document_warnings,
        elapsed_s=total,
        source_kind=kind,
        source_sha256=source_digest,
    )