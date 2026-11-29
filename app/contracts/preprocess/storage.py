"""Object-storage abstraction for page images.

Production writes to the private bucket through an ``ObjectStore`` implementation;
the local filesystem implementation shipped here uses the same key layout, so a
deployment only swaps the backend. Keys never embed absolute paths, which keeps
the database rows portable and keeps host details out of the record.
"""
from __future__ import annotations

import io
from pathlib import Path
from typing import Protocol, runtime_checkable

import numpy as np
from PIL import Image

PAGE_KEY_TEMPLATE = "contracts/{contract_id}/page-{page_no:03d}.png"
BINARY_KEY_TEMPLATE = "contracts/{contract_id}/page-{page_no:03d}-bin.png"


@runtime_checkable
class ObjectStore(Protocol):
    """Minimal store contract: write bytes under a key, read them back."""

    def put(self, key: str, payload: bytes) -> str: ...

    def get(self, key: str) -> bytes: ...


def page_key(contract_id: str, page_no: int) -> str:
    return PAGE_KEY_TEMPLATE.format(contract_id=contract_id, page_no=page_no)


def binary_key(contract_id: str, page_no: int) -> str:
    return BINARY_KEY_TEMPLATE.format(contract_id=contract_id, page_no=page_no)


class LocalObjectStore:
    """Filesystem-backed store; the constructor argument is the bucket mount point."""

    def __init__(self, root: Path | str) -> None:
        self.root = Path(root)

    def _path(self, key: str) -> Path:
        candidate = (self.root / key).resolve()
        base = self.root.resolve()
        if base != candidate and base not in candidate.parents:
            raise ValueError(f"key escapes storage root: {key}")
        return candidate

    def put(self, key: str, payload: bytes) -> str:
        target = self._path(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(payload)
        return key

    def get(self, key: str) -> bytes:
        return self._path(key).read_bytes()


def encode_png(image: np.ndarray) -> bytes:
    """Encode a numpy image (2D grayscale or HxWx3) as PNG bytes."""
    buffer = io.BytesIO()
    array = image
    if array.ndim == 2:
        mode = "L"
    elif array.shape[2] == 4:
        mode = "RGBA"
    else:
        mode = "RGB"
    Image.fromarray(array, mode=mode).save(buffer, format="PNG", optimize=False)
    return buffer.getvalue()


def decode_png(payload: bytes) -> np.ndarray:
    with Image.open(io.BytesIO(payload)) as handle:
        return np.array(handle.convert("RGB"))
