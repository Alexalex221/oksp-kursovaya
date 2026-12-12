import asyncio
import hashlib
from urllib.parse import urlsplit

import httpx
import pytest

from app import storage
from app.config import settings
from db import files, manage, seed

PNG = b"\x89PNG\r\n\x1a\n"
SMALL = seed.SIZES["small"]


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def download(location: str) -> httpx.Response:
    url = urlsplit(location)._replace(netloc=urlsplit(settings.s3_endpoint).netloc).geturl()
    return httpx.get(url, headers={"Host": urlsplit(settings.s3_public_endpoint).netloc})


def fetch(client, path: str) -> httpx.Response:
    response = client.get(path, follow_redirects=False)
    assert response.status_code == 307
    return download(response.headers["location"])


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
def test_seeded_file_is_served_by_storage(authorized, kind):
    response = authorized.get(f"/api/books/1/files/{kind}", follow_redirects=False)
    assert response.status_code == 307
    location = response.headers["location"]
    assert location.startswith(f"{settings.s3_public_endpoint}/{settings.s3_bucket}/books/1/{kind}/")
    assert f"X-Amz-Expires={settings.file_link_seconds}" in location
    stored = download(location)
    assert stored.status_code == 200
    assert stored.headers["content-type"] == "image/png"
    assert stored.content == files.make(kind, 1)[1]
    assert f"book-1-{kind}.png" in stored.headers["content-disposition"]


def test_forged_link_is_rejected_by_storage(authorized):
    location = authorized.get("/api/books/1/files/cover", follow_redirects=False).headers["location"]
    assert download(location.replace("X-Amz-Signature=", "X-Amz-Signature=0")).status_code == 403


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
    assert fetch(authorized, path).content == first

    second = b"%PDF-1.4 not really a cover"
    assert authorized.put(path, content=second, headers={"Content-Type": "application/pdf"}).status_code == 415
    second = files.make("cover", 1002)[1]
    replaced = authorized.put(path, content=second, headers={"Content-Type": "image/png"})
    assert replaced.status_code == 200
    downloaded = fetch(authorized, path).content
    assert sha256(downloaded) == sha256(second) == replaced.json()["sha256"]
    assert not storage.exists(storage.object_key(book_id, "cover", sha256(first)))
    assert authorized.get(f"/api/books/{book_id}").json()["files"]["cover"]["sha256"] == sha256(second)


def test_scan_accepts_pdf(authorized):
    data = b"%PDF-1.4\n% test scan\n"
    path = f"/api/books/{SMALL.scans + 3}/files/scan"
    response = authorized.put(path, content=data, headers={"Content-Type": "application/pdf"})
    assert response.status_code == 201
    got = fetch(authorized, path)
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
    assert fetch(authorized, "/api/books/1/files/cover").content == files.make("cover", 1)[1]


def test_move_files_moves_bytes_from_database_to_storage(monkeypatch):
    monkeypatch.setattr(settings, "db_schema", settings.db_schema + "_move")
    made = {kind: files.make(kind, 1) for kind in ("cover", "scan")}

    async def run():
        conn = await manage.connect()
        schema = manage.schema_name()
        try:
            await conn.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE")
            await conn.execute(f"CREATE SCHEMA {schema}")
            await conn.execute(
                "CREATE TABLE book_files (book_id integer, kind text, content_type text, size integer,"
                " sha256 text, data bytea, PRIMARY KEY (book_id, kind))"
            )
            for kind, (content_type, data, digest) in made.items():
                await conn.execute(
                    "INSERT INTO book_files VALUES (1, $1, $2, $3, $4, $5)", kind, content_type, len(data), digest, data
                )
            moved = await manage.move_files(conn)
            columns = await conn.fetch(
                "SELECT column_name FROM information_schema.columns WHERE table_schema = $1 AND table_name = 'book_files'",
                schema,
            )
            rows = await conn.fetch("SELECT kind, sha256, object_key FROM book_files")
            again = await manage.move_files(conn)
            await conn.execute(f"DROP SCHEMA {schema} CASCADE")
            return moved, {c["column_name"] for c in columns}, rows, again
        finally:
            await conn.close()

    moved, columns, rows, again = asyncio.run(run())
    assert moved == 2 and again == 0
    assert "data" not in columns and "object_key" in columns
    for row in rows:
        assert storage.read(row["object_key"]) == made[row["kind"]][1]
