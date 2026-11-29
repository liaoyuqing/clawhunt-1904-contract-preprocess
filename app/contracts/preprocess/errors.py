"""Domain errors. ``error_code`` values are part of the API contract."""
from __future__ import annotations


class PreprocessError(Exception):
    """Base class; every subclass carries a stable ``error_code``."""

    error_code = "preprocess_failed"

    def __init__(self, message: str, *, detail: dict | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.detail = detail or {}

    def as_dict(self) -> dict:
        return {"error_code": self.error_code, "message": self.message, "detail": self.detail}


class UnsupportedSourceError(PreprocessError):
    error_code = "unsupported_source"


class ConversionError(PreprocessError):
    error_code = "convert_failed"


class PreprocessTimeout(PreprocessError):
    """Whole-document budget (default 300 s) exceeded -> error_code=preprocess_timeout."""

    error_code = "preprocess_timeout"
