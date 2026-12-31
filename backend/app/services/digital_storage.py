"""Private file storage and bounded byte-range delivery."""

import os
import re
import shutil
from functools import lru_cache, partial
from pathlib import Path
from typing import BinaryIO
from urllib.parse import quote

from fastapi import HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse

from app.core.config import get_settings
from app.models.digital import StoredFile

CHUNK_BYTES = 5 * 1024**2
READ_BYTES = 256 * 1024
INLINE_TYPES = {"video/mp4", "video/webm", "audio/mpeg", "audio/mp4", "audio/webm", "text/vtt"}
SAFE_CONTENT_TYPE = r"^[a-z0-9!#$&^_.+-]{1,39}/[a-z0-9!#$&^_.+-]{1,39}$"


class StorageError(Exception):
    pass


def filename(value: str) -> str:
    value = value.strip()
    if not value or value in {".", ".."} or any(
        char in "/\\:" or (not char.isprintable() and char != "\u200c") for char in value
    ):
        raise ValueError("Invalid filename")
    return value


def _private_path(root: str, key: str) -> Path:
    if not re.fullmatch(r"[a-f0-9-]{36}", key):
        raise StorageError("Invalid object identifier")
    directory = Path(root).resolve()
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = directory / key
    if path.is_symlink():
        raise StorageError("Invalid object path")
    return path


def staging_path(key: str) -> Path:
    return _private_path(get_settings().digital_stage_root, key)


def _object_path(key: str) -> Path:
    return _private_path(get_settings().digital_local_root, key)


def append_chunk(key: str, offset: int, data: bytes) -> None:
    path = staging_path(key)
    descriptor = os.open(path, os.O_CREAT | os.O_RDWR | getattr(os, "O_BINARY", 0), 0o600)
    with os.fdopen(descriptor, "r+b") as output:
        if output.seek(0, os.SEEK_END) < offset:
            raise StorageError("Staging volume lost committed chunks")
        # A previous process may have written bytes before its database commit failed.
        output.truncate(offset)
        output.seek(offset)
        output.write(data)
        output.flush()
        os.fsync(output.fileno())


@lru_cache(maxsize=4)
def _s3_client(endpoint: str, region: str, addressing: str, access_key: str, secret_key: str):
    import boto3
    from botocore.config import Config

    return boto3.client(
        "s3", endpoint_url=endpoint, region_name=region,
        aws_access_key_id=access_key, aws_secret_access_key=secret_key,
        config=Config(
            signature_version="s3v4", connect_timeout=8, read_timeout=60,
            retries={"mode": "standard", "max_attempts": 2}, s3={"addressing_style": addressing},
            request_checksum_calculation="when_required", response_checksum_validation="when_required",
        ),
    )


def _s3(key: str):
    settings = get_settings()
    settings.validate_digital_storage()
    client = _s3_client(
        settings.digital_s3_endpoint, settings.digital_s3_region, settings.digital_s3_addressing_style,
        settings.digital_s3_access_key, settings.digital_s3_secret_key,
    )
    return client, settings.digital_s3_bucket, f"{settings.digital_s3_prefix}/{key}"


def write_file(file: StoredFile, source: Path) -> None:
    """Finalize idempotently at a server-managed object key."""
    try:
        if source.stat().st_size != file.size_bytes:
            raise StorageError("Staged size does not match the declared size")
        if file.backend == "local":
            destination = _object_path(file.object_key)
            partial_path = destination.with_suffix(".partial")
            try:
                # Stage and final storage may be on different volumes.
                descriptor = os.open(
                    partial_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_BINARY", 0), 0o600,
                )
                with os.fdopen(descriptor, "wb") as target, source.open("rb") as stream:
                    shutil.copyfileobj(stream, target, READ_BYTES)
                    target.flush()
                    os.fsync(target.fileno())
                os.replace(partial_path, destination)
            finally:
                partial_path.unlink(missing_ok=True)
            return
        if file.backend != "s3":
            raise StorageError("Unknown storage backend")
        from boto3.s3.transfer import TransferConfig

        client, bucket, key = _s3(file.object_key)
        extra = {"ContentType": "application/octet-stream"}
        if sse := get_settings().digital_s3_sse:
            extra["ServerSideEncryption"] = sse
        client.upload_file(
            str(source), bucket, key, ExtraArgs=extra,
            Config=TransferConfig(multipart_threshold=16 * 1024**2, max_concurrency=2),
        )
        if client.head_object(Bucket=bucket, Key=key)["ContentLength"] != file.size_bytes:
            raise StorageError("Stored size does not match the declared size")
    except Exception as exc:
        raise StorageError("Private file could not be stored") from exc


def remove_file(backend: str, object_key: str) -> None:
    if backend == "local":
        path = _object_path(object_key)
        path.unlink(missing_ok=True)
        path.with_suffix(".partial").unlink(missing_ok=True)
    elif backend == "s3":
        client, bucket, key = _s3(object_key)
        client.delete_object(Bucket=bucket, Key=key)


def _byte_range(header: str | None, size: int) -> tuple[int, int, bool]:
    if header is None:
        return 0, size - 1, False
    match = re.fullmatch(r"bytes=([0-9]{0,20})-([0-9]{0,20})", header)
    if match:
        first, last = match.groups()
        if first:
            start = int(first)
            end = min(int(last), size - 1) if last else size - 1
            if start <= end:
                return start, end, True
        elif last and int(last):
            return max(0, size - int(last)), size - 1, True
    raise HTTPException(416, "Invalid range", headers={"Content-Range": f"bytes */{size}"})


def _open(file: StoredFile, start: int, end: int, partial_request: bool) -> BinaryIO:
    if file.backend == "local":
        path = _object_path(file.object_key)
        if path.stat().st_size != file.size_bytes:
            raise StorageError("Private object length changed")
        stream = path.open("rb")
        stream.seek(start)
        return stream
    if file.backend != "s3":
        raise StorageError("Unknown storage backend")
    client, bucket, key = _s3(file.object_key)
    ranges = {"Range": f"bytes={start}-{end}"} if partial_request else {}
    response = client.get_object(Bucket=bucket, Key=key, **ranges)
    if response["ContentLength"] != end - start + 1:
        response["Body"].close()
        raise StorageError("Private object length changed")
    return response["Body"]


async def file_response(file: StoredFile, request: Request, inline: bool = False) -> StreamingResponse:
    start, end, partial_request = _byte_range(request.headers.get("range"), file.size_bytes)
    try:
        # Open before sending headers so a provider outage does not consume a download allowance.
        stream = await run_in_threadpool(_open, file, start, end, partial_request)
    except Exception as exc:
        raise HTTPException(503, "Private storage unavailable") from exc

    length = end - start + 1

    def chunks():
        try:
            remaining = length
            while remaining:
                chunk = stream.read(min(READ_BYTES, remaining))
                if not chunk:
                    raise StorageError("Private object stream ended early")
                remaining -= len(chunk)
                yield chunk
        finally:
            stream.close()

    play_inline = inline and file.content_type in INLINE_TYPES
    disposition = "inline" if play_inline else "attachment"
    headers = {
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'none'; sandbox",
        "Referrer-Policy": "no-referrer",
        "Accept-Ranges": "bytes",
        "Content-Length": str(length),
        "Content-Disposition": f"{disposition}; filename*=UTF-8''{quote(file.filename, safe='')}",
    }
    if partial_request:
        headers["Content-Range"] = f"bytes {start}-{end}/{file.size_bytes}"
    response = StreamingResponse(
        chunks(), status_code=206 if partial_request else 200, headers=headers,
        media_type=file.content_type if play_inline else "application/octet-stream",
        background=partial(run_in_threadpool, stream.close),
    )
    return response
