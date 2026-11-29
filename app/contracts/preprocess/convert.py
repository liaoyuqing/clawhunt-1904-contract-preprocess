"""DOCX -> PDF conversion through the container-local LibreOffice (headless).

No online conversion service is ever contacted: the only executable used is a
local ``soffice`` binary resolved from ``PATH`` or ``SOFFICE_BIN``.

For tests and for environments without LibreOffice the converter is injected
through the :class:`DocxConverter` protocol (see ``tests/test_preprocess.py``
and the ``stub`` module), which is the documented integration point.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Protocol, runtime_checkable

from .errors import ConversionError

DEFAULT_TIMEOUT_S = 120


@runtime_checkable
class DocxConverter(Protocol):
    """Contract every converter must satisfy."""

    def to_pdf(self, source: Path, workdir: Path) -> Path:
        """Convert ``source`` (a .docx file) into a .pdf file inside ``workdir``."""
        ...


def find_soffice() -> str | None:
    """Locate a local LibreOffice binary without touching the network."""
    explicit = os.environ.get("SOFFICE_BIN")
    if explicit and Path(explicit).is_file():
        return explicit
    for name in ("soffice", "libreoffice"):
        found = shutil.which(name)
        if found:
            return found
    for candidate in (
        r"C:\Program Files\LibreOffice\program\soffice.exe",
        r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
        "/usr/bin/soffice",
        "/usr/lib/libreoffice/program/soffice",
    ):
        if Path(candidate).is_file():
            return candidate
    return None


class LibreOfficeConverter:
    """Real converter: ``soffice --headless --convert-to pdf``."""

    def __init__(self, binary: str | None = None, timeout_s: int = DEFAULT_TIMEOUT_S) -> None:
        self.binary = binary or find_soffice()
        self.timeout_s = timeout_s

    @property
    def available(self) -> bool:
        return bool(self.binary)

    def to_pdf(self, source: Path, workdir: Path) -> Path:
        if not self.binary:
            raise ConversionError(
                "LibreOffice binary not found; set SOFFICE_BIN or inject a converter",
                detail={"hint": "install libreoffice-core in the image"},
            )
        workdir.mkdir(parents=True, exist_ok=True)
        profile = Path(tempfile.mkdtemp(prefix="lo-profile-", dir=str(workdir)))
        cmd = [
            str(self.binary),
            "--headless",
            "--norestore",
            "--invisible",
            f"-env:UserInstallation={profile.as_uri()}",
            "--convert-to",
            "pdf:writer_pdf_Export",
            "--outdir",
            str(workdir),
            str(source),
        ]
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=self.timeout_s,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise ConversionError("LibreOffice timed out", detail={"cmd": cmd[0]}) from exc
        produced = workdir / (source.stem + ".pdf")
        if proc.returncode != 0 or not produced.is_file():
            raise ConversionError(
                "LibreOffice did not produce a PDF",
                detail={"returncode": proc.returncode, "stderr": proc.stderr[-2000:]},
            )
        return produced


def default_converter() -> DocxConverter:
    """Converter used by production ``preprocess`` calls.

    Tests inject a stub instead so the suite stays hermetic; the same
    :class:`DocxConverter` protocol is implemented by both.
    """
    return LibreOfficeConverter()
