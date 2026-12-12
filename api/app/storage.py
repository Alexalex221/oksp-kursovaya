from datetime import timedelta
from io import BytesIO
from urllib.parse import urlsplit

from minio import Minio
from minio.error import S3Error

from app.config import settings


def _client(url: str) -> Minio:
    parts = urlsplit(url)
    return Minio(
        parts.netloc,
        access_key=settings.s3_access_key,
        secret_key=settings.s3_secret_key,
        secure=parts.scheme == "https",
        region=settings.s3_region,
    )


internal = _client(settings.s3_endpoint)
public = _client(settings.s3_public_endpoint)


def object_key(book_id: int, kind: str, sha256: str) -> str:
    return f"books/{book_id}/{kind}/{sha256}"


def ensure_bucket() -> None:
    if not internal.bucket_exists(settings.s3_bucket):
        internal.make_bucket(settings.s3_bucket)


def put(key: str, data: bytes, content_type: str) -> None:
    internal.put_object(settings.s3_bucket, key, BytesIO(data), len(data), content_type=content_type)


def exists(key: str) -> bool:
    try:
        internal.stat_object(settings.s3_bucket, key)
    except S3Error as error:
        if error.code == "NoSuchKey":
            return False
        raise
    return True


def read(key: str) -> bytes:
    response = internal.get_object(settings.s3_bucket, key)
    try:
        return response.read()
    finally:
        response.close()
        response.release_conn()


def remove(key: str) -> None:
    internal.remove_object(settings.s3_bucket, key)


def link(key: str, filename: str) -> str:
    return public.presigned_get_object(
        settings.s3_bucket,
        key,
        expires=timedelta(seconds=settings.file_link_seconds),
        response_headers={"response-content-disposition": f'inline; filename="{filename}"'},
    )


def volume() -> tuple[int, int]:
    objects = list(internal.list_objects(settings.s3_bucket, recursive=True))
    return len(objects), sum(o.size for o in objects)
