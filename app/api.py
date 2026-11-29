"""Thin FastAPI surface around :func:`preprocess`.

The route only adapts transport concerns (multipart upload, error mapping);
all preprocessing logic lives in ``pipeline.py`` so it is testable without a
server. The contract file is stored under the configured upload root and the
pipeline is invoked with the deployment engine from ``DATABASE_URL``.
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

from fastapi import APIRouter, FastAPI, File, HTTPException, UploadFile

from .contracts.preprocess.convert import default_converter
from .contracts.preprocess.db import create_schema, make_engine
from .contracts.preprocess.errors import PreprocessError, PreprocessTimeout, UnsupportedSourceError
from .contracts.preprocess.pipeline import preprocess

UPLOAD_ROOT = Path(os.environ.get("CONTRACT_UPLOAD_ROOT", "var/uploads"))
STORAGE_ROOT = Path(os.environ.get("PAGE_IMAGE_ROOT", "var/page-images"))

router = APIRouter(prefix="/contracts", tags=["contracts"])


def _engine():
    engine = make_engine()
    create_schema(engine)
    return engine


@router.post("/{contract_id}/preprocess")
def preprocess_contract(contract_id: str, file: UploadFile = File(...)) -> dict:
    """Preprocess one uploaded contract and return its page diagnostics."""
    suffix = Path(file.filename or "upload").suffix.lower()
    if suffix not in {".docx", ".pdf", ".jpg", ".jpeg", ".png"}:
        raise HTTPException(status_code=415, detail="unsupported_source")

    UPLOAD_ROOT.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        dir=UPLOAD_ROOT, suffix=suffix, delete=False
    ) as handle:
        handle.write(file.file.read())
        staged = Path(handle.name)
    try:
        result = preprocess(
            contract_id,
            staged,
            engine=_engine(),
            converter=default_converter(),
            storage_root=STORAGE_ROOT,
        )
    except PreprocessTimeout as exc:
        raise HTTPException(status_code=504, detail=exc.as_dict()) from exc
    except UnsupportedSourceError as exc:
        raise HTTPException(status_code=415, detail=exc.as_dict()) from exc
    except PreprocessError as exc:
        raise HTTPException(status_code=500, detail=exc.as_dict()) from exc
    finally:
        staged.unlink(missing_ok=True)

    return {
        "contract_id": result.contract_id,
        "page_count": result.page_count,
        "source_kind": result.source_kind,
        "warnings": result.warnings,
        "pages": [
            {
                "page_no": page.page_no,
                "width_px": page.width_px,
                "height_px": page.height_px,
                "rotated_deg": page.rotated_deg,
                "rotation_direction": page.rotation_direction,
                "skew_detected_deg": round(page.skew_detected_deg, 3),
                "skew_applied_deg": round(page.skew_applied_deg, 3),
                "has_text_layer": page.has_text_layer,
                "image_key": page.image_key,
                "binary_image_key": page.binary_image_key,
            }
            for page in result.pages
        ],
    }


def create_app() -> FastAPI:
    application = FastAPI(title="Contract preprocessing", version="1.0.0")
    application.include_router(router)

    @application.get("/health")
    def health() -> dict:
        """Liveness probe; reports whether the local LibreOffice binary is present."""
        from .contracts.preprocess.convert import find_soffice

        return {
            "status": "ok",
            "libreoffice": "available" if find_soffice() else "missing",
        }

    return application


app = create_app()