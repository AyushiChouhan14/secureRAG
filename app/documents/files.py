"""Check an upload before it is allowed onto disk.

The name the browser sends is display text only. The file is stored as
storage/uploads/{document id}, which is a UUID we generate. That path cannot
contain a slash from the client.
"""

import os
import zipfile
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import BinaryIO
from uuid import UUID

UPLOAD_ROOT = Path(__file__).resolve().parents[2] / "storage" / "uploads"

ALLOWED_SUFFIXES = {".pdf", ".docx", ".txt", ".md"}
PDF_MAGIC = b"%PDF"
ZIP_MAGIC = b"PK\x03\x04"
CONTENT_TYPES = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".txt": "text/plain",
    ".md": "text/markdown",
}


class UploadRejected(Exception):
    """The file is not stored. `reason` is a short audit code, never the file body."""

    def __init__(self, message: str, *, reason: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.reason = reason
        self.status_code = status_code


@dataclass(frozen=True)
class AcceptedFile:
    display_name: str
    suffix: str
    content_type: str
    data: bytes


def upload_root() -> Path:
    root = UPLOAD_ROOT.resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def stored_path(document_id: UUID) -> Path:
    """Path for this document. Reject anything that would leave the upload directory."""
    root = upload_root()
    path = (root / str(document_id)).resolve()
    if path.parent != root:
        raise UploadRejected("That file name is not allowed.", reason="bad_name")
    return path


def read_limited(source: BinaryIO, max_bytes: int) -> bytes:
    """Read at most max_bytes. One extra byte tells us the file is too big."""
    data = source.read(max_bytes + 1)
    if not isinstance(data, bytes):
        raise UploadRejected("This file type is not allowed.", reason="bad_type")
    if len(data) > max_bytes:
        raise UploadRejected("The file is larger than the upload limit.", reason="too_large", status_code=413)
    if len(data) == 0:
        raise UploadRejected("The file is empty.", reason="empty")
    return data


def accept_upload(filename: str | None, data: bytes) -> AcceptedFile:
    """Extension and magic bytes both have to match. The stored name is not this filename."""
    display_name, suffix = _display_name(filename)
    _check_magic(suffix, data)
    return AcceptedFile(
        display_name=display_name,
        suffix=suffix,
        content_type=CONTENT_TYPES[suffix],
        data=data,
    )


def write_private(path: Path, data: bytes) -> None:
    """Create the file as mode 0600 so other accounts on the machine cannot read it."""
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    fd = os.open(path, flags, 0o600)
    try:
        os.write(fd, data)
    finally:
        os.close(fd)
    os.chmod(path, 0o600)


def _display_name(filename: str | None) -> tuple[str, str]:
    if filename is None or "\x00" in filename or "/" in filename or "\\" in filename or ".." in filename:
        raise UploadRejected("That file name is not allowed.", reason="bad_name")
    cleaned = "".join(character for character in filename if character.isprintable()).strip()
    if not cleaned or cleaned in {".", ".."} or len(cleaned) > 200:
        raise UploadRejected("That file name is not allowed.", reason="bad_name")
    suffix = Path(cleaned).suffix.lower()
    if suffix not in ALLOWED_SUFFIXES:
        raise UploadRejected("This file type is not allowed.", reason="bad_type")
    return cleaned, suffix


def _check_magic(suffix: str, data: bytes) -> None:
    if suffix == ".pdf":
        # The PDF spec allows a short preamble before %PDF.
        if PDF_MAGIC not in data[:1024]:
            raise UploadRejected("The file contents do not match its type.", reason="bad_magic")
        return
    if suffix == ".docx":
        if not data.startswith(ZIP_MAGIC) or not _zip_has_word_document(data):
            raise UploadRejected("The file contents do not match its type.", reason="bad_magic")
        return
    if b"\x00" in data or data.startswith(PDF_MAGIC) or data.startswith(b"PK") or data.startswith(b"MZ"):
        raise UploadRejected("The file contents do not match its type.", reason="bad_magic")
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        raise UploadRejected("The file contents do not match its type.", reason="bad_magic") from None


def _zip_has_word_document(data: bytes) -> bool:
    try:
        with zipfile.ZipFile(BytesIO(data)) as archive:
            return "word/document.xml" in archive.namelist()
    except zipfile.BadZipFile:
        return False
