"""DOCX -> PDF conversion through the container-local LibreOffice (headless).

No online conversion service is ever contacted: the only process started is a
local ``soffice`` binary resolved from ``SOFFICE_BIN`` or ``PATH``.

``LibreOfficeConverter`` is the production implementation and it is exercised by
the test suite: ``tests/test_converter.py`` substitutes a CLI-compatible local
executable whose command line matches ``soffice`` exactly, so argument
construction, subprocess handling, timeout, non-zero exit and output discovery
all run for real. ``binary`` accepts an argv prefix as well as a single path,
which is how an interpreter plus script can stand in for the binary.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Protocol, Sequence, runtime_checkable

from .errors import ConversionError

DEFAULT_TIMEOUT_S = 120
CONVERT_TO_TARGET = "pdf:writer_pdf_Export"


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
        "/usr/bin/libreoffice",
        "/usr/lib/libreoffice/program/soffice",
    ):
        if Path(candidate).is_file():
            return candidate
    return None


def normalize_binary(binary: str | Sequence[str] | None) -> list[str] | None:
    """Turn a binary spec into an argv prefix.

    A plain path is a one-element prefix. A ``.py`` file is run with the current
    interpreter, which lets the suite substitute a CLI-compatible stand-in for
    ``soffice`` without changing this class.
    """
    if binary is None:
        return None
    if isinstance(binary, str):
        if binary.lower().endswith(".py"):
            return [sys.executable, binary]
        return [binary]
    parts = list(binary)
    if not parts:
        return None
    if parts[0].lower().endswith(".py"):
        return [sys.executable, *parts]
    return parts


class LibreOfficeConverter:
    """Real converter: ``soffice --headless --convert-to pdf --outdir <dir> <src>``."""

    def __init__(
        self,
        binary: str | Sequence[str] | None = None,
        timeout_s: int = DEFAULT_TIMEOUT_S,
    ) -> None:
        resolved = binary if binary is not None else find_soffice()
        self.argv_prefix = normalize_binary(resolved)
        self.timeout_s = timeout_s

    @property
    def binary(self) -> str | None:
        return self.argv_prefix[0] if self.argv_prefix else None

    @property
    def available(self) -> bool:
        return bool(self.argv_prefix)

    def command(self, source: Path, workdir: Path, profile: Path) -> list[str]:
        """The exact argument vector handed to the local process."""
        assert self.argv_prefix is not None
        return [
            *self.argv_prefix,
            "--headless",
            "--norestore",
            "--invisible",
            f"-env:UserInstallation={profile.as_uri()}",
            "--convert-to",
            CONVERT_TO_TARGET,
            "--outdir",
            str(workdir),
            str(source),
        ]

    def to_pdf(self, source: Path, workdir: Path) -> Path:
        if not self.argv_prefix:
            raise ConversionError(
                "LibreOffice binary not found; set SOFFICE_BIN or inject a converter",
                detail={"hint": "install libreoffice-writer in the image"},
            )
        workdir.mkdir(parents=True, exist_ok=True)
        profile = Path(tempfile.mkdtemp(prefix="lo-profile-", dir=str(workdir)))
        cmd = self.command(source, workdir, profile)
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=self.timeout_s,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise ConversionError(
                "LibreOffice timed out",
                detail={"timeout_s": self.timeout_s, "binary": self.binary},
            ) from exc
        produced = workdir / (source.stem + ".pdf")
        if proc.returncode != 0 or not produced.is_file():
            raise ConversionError(
                "LibreOffice did not produce a PDF",
                detail={"returncode": proc.returncode, "stderr": proc.stderr[-2000:]},
            )
        return produced


def default_converter() -> DocxConverter:
    """Converter used by production ``preprocess`` calls."""
    return LibreOfficeConverter()
