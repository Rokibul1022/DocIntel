"""Store uploaded files under random names."""

import hashlib
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

CHUNK_SIZE = 1024 * 1024


class FileTooLargeError(Exception):
    pass


@dataclass(frozen=True)
class StoredFile:
    stored_name: str
    size_bytes: int
    sha256: str


def save_stream(source: BinaryIO, upload_dir: Path, extension: str, max_bytes: int) -> StoredFile:
    """Copy `source` to a randomly named file, hashing it and enforcing the size limit."""
    upload_dir.mkdir(parents=True, exist_ok=True)
    stored_name = f"{uuid.uuid4().hex}{extension}"
    target = upload_dir / stored_name
    digest = hashlib.sha256()
    size = 0
    try:
        with target.open("xb") as sink:
            while chunk := source.read(CHUNK_SIZE):
                size += len(chunk)
                if size > max_bytes:
                    raise FileTooLargeError
                digest.update(chunk)
                sink.write(chunk)
    except BaseException:
        target.unlink(missing_ok=True)
        raise
    return StoredFile(stored_name, size, digest.hexdigest())


def delete_stored(upload_dir: Path, stored_name: str) -> None:
    (upload_dir / stored_name).unlink(missing_ok=True)
