"""File helpers: checksums, durable writes and a copy that never overwrites."""

from __future__ import annotations

import contextlib
import hashlib
import os
import shutil
import tempfile
from pathlib import Path


def file_checksum(path: Path) -> str:
    """SHA-256 of the file's bytes, as hex."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 16), b""):
            digest.update(chunk)
    return digest.hexdigest()


def fsync_file(path: Path) -> None:
    """Flush a file to disk, so a power cut after the run log is updated cannot lose it."""
    with path.open("rb+") as handle:
        os.fsync(handle.fileno())


def fsync_dir(folder: Path) -> None:
    """Flush a folder entry (a rename or new link) to disk on POSIX; Windows has no equivalent call."""
    if os.name != "posix":
        return
    fd = os.open(folder, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def temp_beside(path: Path) -> Path:
    """Create an empty temp file in the same folder as `path` (so a rename into place is atomic)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    os.close(fd)
    return Path(name)


def copy_no_overwrite(source: Path, dest: Path, checksum: str) -> bool:
    """Copy `source` to `dest` unless something already exists at `dest`.

    The bytes go to a temp file first and are checked against `checksum`; the temp file is then
    hard-linked to `dest`. A hard link fails if `dest` exists, on Windows and POSIX alike, so the
    file appears whole or not at all and an existing file is never replaced.

    Returns:
        True if the file was copied, False if `dest` already existed (the caller decides what it is).

    Raises:
        OSError: If the copy cannot be made or does not match `checksum`.
    """
    tmp = temp_beside(dest)
    try:
        with source.open("rb") as src, tmp.open("wb") as out:
            shutil.copyfileobj(src, out)
            out.flush()
            os.fsync(out.fileno())
        if file_checksum(tmp) != checksum:
            raise OSError(f"the copy of {source.name} does not match the saved workbook")
        try:
            os.link(tmp, dest)
        except FileExistsError:
            return False
        except OSError as exc:
            raise OSError(
                exc.errno, f"{exc.strerror or exc} (the delivered folder must be on a drive with hard links)"
            ) from exc
        fsync_dir(dest.parent)
        return True
    finally:
        # A failed clean-up (for example, a virus scanner holding the temp file) must not turn a
        # finished copy into a reported failure.
        with contextlib.suppress(OSError):
            tmp.unlink(missing_ok=True)
