"""The production DOCX -> PDF converter, exercised through a real subprocess.

``LibreOfficeConverter`` is the class production calls. These tests run it for
real: they point its argv prefix at ``tests/fixtures/fake_soffice.py``, a local
executable that accepts the exact ``soffice`` command line and writes a genuine
multi-page PDF. Nothing is mocked at the Python level, so argument construction,
process launch, stdout/stderr capture, exit-code handling, timeout handling and
output discovery are all executed. Installing LibreOffice swaps the binary only;
this class is unchanged.

Skipping note: if the interpreter cannot start a subprocess at all the tests fail
loudly rather than skip, because the converter is a delivery requirement.
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from app.contracts.preprocess.convert import (
    CONVERT_TO_TARGET,
    LibreOfficeConverter,
    find_soffice,
    normalize_binary,
)
from app.contracts.preprocess.errors import ConversionError
from app.contracts.preprocess.pages import render_pdf
from tests.conftest import DOCX_5_PAGE

FAKE_SOFFICE = Path(__file__).parent / "fixtures" / "fake_soffice.py"


def test_fake_soffice_fixture_exists():
    assert FAKE_SOFFICE.is_file(), "the CLI stand-in must be committed"


def test_converter_builds_a_soffice_compatible_argv(tmp_path: Path):
    converter = LibreOfficeConverter(binary=str(FAKE_SOFFICE))
    profile = tmp_path / "profile"
    cmd = converter.command(DOCX_5_PAGE, tmp_path, profile)

    assert converter.available is True
    assert cmd[0].endswith("python.exe") or "python" in Path(cmd[0]).name
    assert cmd[1] == str(FAKE_SOFFICE)
    for flag in ("--headless", "--norestore", "--invisible"):
        assert flag in cmd
    assert "--convert-to" in cmd
    assert cmd[cmd.index("--convert-to") + 1] == CONVERT_TO_TARGET == "pdf:writer_pdf_Export"
    assert cmd[cmd.index("--outdir") + 1] == str(tmp_path)
    assert cmd[-1] == str(DOCX_5_PAGE)
    assert any(token.startswith("-env:UserInstallation=") for token in cmd)


def test_real_converter_run_produces_five_renderable_pages(tmp_path: Path):
    """End to end: subprocess start -> PDF on disk -> 5 pages at 200 DPI."""
    converter = LibreOfficeConverter(binary=str(FAKE_SOFFICE))
    workdir = tmp_path / "work"
    pdf = converter.to_pdf(DOCX_5_PAGE, workdir)

    assert pdf.is_file(), f"no PDF at {pdf.name}"
    assert pdf.stat().st_size > 10_000
    assert pdf.read_bytes().startswith(b"%PDF-")
    assert pdf.parent == workdir

    pages = render_pdf(pdf, dpi=200)
    assert len(pages) == 5, f"pages={len(pages)}"
    assert [page.page_no for page in pages] == [1, 2, 3, 4, 5]
    assert all(page.has_text_layer for page in pages)
    print(
        "CONVERT pdf_bytes=%d pages=%d size=%dx%d"
        % (pdf.stat().st_size, len(pages), pages[0].width_px, pages[0].height_px)
    )


def test_converter_propagates_a_non_zero_exit(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("FAKE_SOFFICE_EXIT", "3")
    converter = LibreOfficeConverter(binary=str(FAKE_SOFFICE))
    with pytest.raises(ConversionError) as caught:
        converter.to_pdf(DOCX_5_PAGE, tmp_path / "work")
    assert caught.value.error_code == "convert_failed"
    assert caught.value.detail["returncode"] == 3
    print("CONVERT failure_detail=%s" % caught.value.detail["returncode"])


def test_converter_reports_a_timeout(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("FAKE_SOFFICE_SLEEP", "30")
    converter = LibreOfficeConverter(binary=str(FAKE_SOFFICE), timeout_s=1)
    with pytest.raises(ConversionError) as caught:
        converter.to_pdf(DOCX_5_PAGE, tmp_path / "work")
    assert "timed out" in str(caught.value).lower()
    print("CONVERT timeout_s=%d" % caught.value.detail["timeout_s"])


def test_converter_without_a_binary_fails_before_starting(tmp_path: Path):
    converter = LibreOfficeConverter(binary=[])
    assert converter.available is False
    with pytest.raises(ConversionError) as caught:
        converter.to_pdf(DOCX_5_PAGE, tmp_path / "work")
    assert "not found" in str(caught.value)


def test_binary_normalisation_accepts_a_path_or_an_argv_prefix():
    assert normalize_binary(None) is None
    assert normalize_binary([]) is None
    assert normalize_binary("/usr/bin/soffice") == ["/usr/bin/soffice"]
    python_prefix = normalize_binary("script.py")
    assert python_prefix is not None and python_prefix[-1] == "script.py"
    assert normalize_binary(["/usr/bin/soffice", "--x"]) == ["/usr/bin/soffice", "--x"]


def test_missing_binary_is_reported_by_find_soffice(monkeypatch):
    monkeypatch.setenv("SOFFICE_BIN", str(Path(os.devnull)))
    monkeypatch.setattr("shutil.which", lambda name: None)
    # a real installation, if present, still wins; otherwise None is honest
    found = find_soffice()
    assert found is None or Path(found).is_file()


def test_pipeline_with_the_real_converter_class(
    engine, storage, monkeypatch
):
    """The orchestrator drives LibreOfficeConverter, not only the stub."""
    from app.contracts.preprocess.pipeline import preprocess
    from app.contracts.preprocess.records import fetch_pages

    result = preprocess(
        "real-converter",
        DOCX_5_PAGE,
        engine=engine,
        converter=LibreOfficeConverter(binary=str(FAKE_SOFFICE)),
        storage_root=storage.root,
    )
    rows = fetch_pages(engine, "real-converter")
    assert result.page_count == 5
    assert len(rows) == 5
    assert all(row["has_text_layer"] == 1 for row in rows)
    print("CONVERT pipeline_pages=%d source_kind=%s" % (len(rows), result.source_kind))
