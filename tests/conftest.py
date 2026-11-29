"""Pytest fixtures shared by the suite: a hermetic engine, store and converter."""
from __future__ import annotations

import tempfile
from pathlib import Path

import pytest

from app.contracts.preprocess.db import create_schema, make_engine
from app.contracts.preprocess.stub_convert import StubDocxConverter
from app.contracts.preprocess.storage import LocalObjectStore

FIXTURES = Path(__file__).parent / "fixtures"
DOCX_5_PAGE = FIXTURES / "contract_5page.docx"
SKEWED_SCAN = FIXTURES / "scan_skew_3deg.png"
ROTATED_SCAN = FIXTURES / "scan_rotated_90deg.png"
CLEAN_SCAN = FIXTURES / "scan_clean.png"


@pytest.fixture()
def engine():
    """Fresh in-memory SQLAlchemy engine with the doc_contract_page schema."""
    created = make_engine("sqlite+pysqlite:///:memory:")
    create_schema(created)
    yield created
    created.dispose()


@pytest.fixture()
def storage(tmp_path: Path) -> LocalObjectStore:
    return LocalObjectStore(tmp_path / "bucket")


@pytest.fixture()
def converter() -> StubDocxConverter:
    """Offline DOCX -> PDF adapter standing in for LibreOffice headless."""
    return StubDocxConverter()


@pytest.fixture()
def workspace():
    with tempfile.TemporaryDirectory() as handle:
        yield Path(handle)

