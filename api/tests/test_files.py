import hashlib

import pytest

from app.config import settings
from db import files, seed

PNG = b"\x89PNG\r\n\x1a\n"
SMALL = seed.SIZES["small"]


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@pytest.mark.parametrize("path", ["/api/books/1/files/cover", "/api/books/1/files/scan"])
def test_files_require_authorization(client, path):
    assert client.get(path).status_code == 401
    assert client.put(path, content=PNG, headers={"Content-Type": "image/png"}).status_code == 401


def test_generated_files_are_reproducible_png():
    for kind in files.GENERATORS:
        content_type, data, digest = files.make(kind, 1)
        assert content_type == "image/png" and data.startswith(PNG)
        assert files.make(kind, 1)[2] == digest
        assert files.make(kind, 2)[2] != digest


def test_book_card_lists_files(authorized):
    body = authorized.get("/api/books/1").json()
    assert set(body["files"]) == {"cover", "scan"}
    cover = body["files"]["cover"]
    assert cover["url"] == "/api/books/1/files/cover"
    assert cover["sha256"] == files.make("cover", 1)[2]


def test_book_without_files_has_empty_files(authorized):
    body = authorized.get(f"/api/books/{SMALL.covers + 1}").json()
    assert body["files"] == {}


@pytest.mark.parametrize("kind", ["cover", "scan"])
def test_seeded_file_is_returned_byte_for_byte(authorized, kind):
    response = authorized.get(f"/api/books/1/files/{kind}")
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    assert response.content == files.make(kind, 1)[1]
    assert f"book-1-{kind}.png" in response.headers["content-disposition"]


def test_missing_file_is_404(authorized):
    assert authorized.get(f"/api/books/{SMALL.scans + 1}/files/scan").status_code == 404


def test_unknown_kind_is_422(authorized):
    assert authorized.get("/api/books/1/files/photo").status_code == 422


def test_upload_creates_then_replaces_file(authorized):
    book_id = SMALL.covers + 2
    path = f"/api/books/{book_id}/files/cover"
    first = files.make("cover", 1001)[1]
    created = authorized.put(path, content=first, headers={"Content-Type": "image/png"})
    assert created.status_code == 201
    assert created.json()["size"] == len(first) and created.json()["sha256"] == sha256(first)
    assert authorized.get(path).content == first

    second = b"%PDF-1.4 not really a cover"
    assert authorized.put(path, content=second, headers={"Content-Type": "application/pdf"}).status_code == 415
    second = files.make("cover", 1002)[1]
    replaced = authorized.put(path, content=second, headers={"Content-Type": "image/png"})
    assert replaced.status_code == 200
    downloaded = authorized.get(path).content
    assert sha256(downloaded) == sha256(second) == replaced.json()["sha256"]
    assert authorized.get(f"/api/books/{book_id}").json()["files"]["cover"]["sha256"] == sha256(second)


def test_scan_accepts_pdf(authorized):
    data = b"%PDF-1.4\n% test scan\n"
    path = f"/api/books/{SMALL.scans + 3}/files/scan"
    response = authorized.put(path, content=data, headers={"Content-Type": "application/pdf"})
    assert response.status_code == 201
    got = authorized.get(path)
    assert got.content == data and got.headers["content-type"] == "application/pdf"


def test_upload_to_missing_book_is_404(authorized):
    response = authorized.put("/api/books/999999/files/cover", content=PNG, headers={"Content-Type": "image/png"})
    assert response.status_code == 404


def test_empty_upload_is_422(authorized):
    response = authorized.put("/api/books/1/files/cover", content=b"", headers={"Content-Type": "image/png"})
    assert response.status_code == 422


def test_upload_over_limit_is_413(authorized, monkeypatch):
    monkeypatch.setattr(settings, "max_file_bytes", 100)
    response = authorized.put("/api/books/1/files/cover", content=PNG * 20, headers={"Content-Type": "image/png"})
    assert response.status_code == 413
    assert authorized.get("/api/books/1/files/cover").content == files.make("cover", 1)[1]
