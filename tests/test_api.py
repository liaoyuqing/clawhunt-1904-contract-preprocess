"""HTTP adapter tests: multipart upload -> preprocess -> JSON page payload."""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import app.api as api_module
from app.contracts.preprocess.db import create_schema, make_engine
from app.contracts.preprocess.stub_convert import StubDocxConverter
from tests.conftest import CLEAN_SCAN, DOCX_5_PAGE


@pytest.fixture()
def client(tmp_path: Path, monkeypatch):
    engine = make_engine("sqlite+pysqlite:///:memory:")
    create_schema(engine)
    monkeypatch.setattr(api_module, "_engine", lambda: engine)
    monkeypatch.setattr(api_module, "default_converter", lambda: StubDocxConverter())
    monkeypatch.setattr(api_module, "UPLOAD_ROOT", tmp_path / "uploads")
    monkeypatch.setattr(api_module, "STORAGE_ROOT", tmp_path / "images")
    with TestClient(api_module.create_app()) as test_client:
        yield test_client, engine


def test_health_reports_service_and_libreoffice_state(client):
    test_client, _engine = client
    response = test_client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["libreoffice"] in {"available", "missing"}


def test_upload_docx_returns_five_pages(client):
    test_client, engine = client
    payload = DOCX_5_PAGE.read_bytes()
    response = test_client.post(
        "/contracts/api-contract/preprocess",
        files={
            "file": (
                DOCX_5_PAGE.name,
                payload,
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["page_count"] == 5
    assert body["source_kind"] == "docx"
    assert [page["page_no"] for page in body["pages"]] == [1, 2, 3, 4, 5]
    assert all(page["has_text_layer"] for page in body["pages"])
    assert body["pages"][0]["image_key"].startswith("contracts/api-contract/")

    from app.contracts.preprocess.records import count_pages

    assert count_pages(engine, "api-contract") == 5


def test_upload_unsupported_extension_is_rejected(client):
    test_client, _engine = client
    response = test_client.post(
        "/contracts/bad/preprocess",
        files={"file": ("notes.txt", b"plain text", "text/plain")},
    )
    assert response.status_code == 415


def test_upload_png_is_a_single_page(client):
    test_client, _engine = client
    response = test_client.post(
        "/contracts/png-contract/preprocess",
        files={"file": (CLEAN_SCAN.name, CLEAN_SCAN.read_bytes(), "image/png")},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["page_count"] == 1
    assert body["pages"][0]["rotated_deg"] == 0
