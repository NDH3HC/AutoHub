"""Source fingerprint for the open MasterSheet: detects an external change before Save writes anything. No Qt.

The content hash is the authority. Size and modification time are recorded for information only, because a
timestamp can change without a content change and a content change can keep the same size.
"""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class SourceFingerprint:
    path: str
    size: int
    modified_ns: int
    sha256: str


def path_key(path: str | Path) -> str:
    return os.path.normcase(str(Path(path).resolve()))


def fingerprint_bytes(path: str | Path, data: bytes, modified_ns: int) -> SourceFingerprint:
    """Fingerprint of bytes already read from `path`; used so the hash and the baseline come from one read."""
    return SourceFingerprint(
        path=path_key(path),
        size=len(data),
        modified_ns=modified_ns,
        sha256=hashlib.sha256(data).hexdigest(),
    )


def fingerprint_file(path: str | Path) -> SourceFingerprint:
    """Fingerprint of the file on disk now. Streams the file so large workbooks are not loaded twice."""
    target = Path(path)
    digest = hashlib.sha256()
    with target.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    stat = target.stat()
    return SourceFingerprint(
        path=path_key(target),
        size=stat.st_size,
        modified_ns=stat.st_mtime_ns,
        sha256=digest.hexdigest(),
    )


def is_unchanged(expected: SourceFingerprint, current: SourceFingerprint) -> bool:
    """True when the content on disk is the same as when the document was opened."""
    return expected.size == current.size and expected.sha256 == current.sha256
