#!/usr/bin/env python3
"""Create a UTF-8-safe ZIP bundle for the ArborRelay remote MCP package."""

from __future__ import annotations

import os
import sys
import tempfile
import zipfile
from pathlib import Path


def is_reparse_point(path: Path) -> bool:
    return path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction())


def create_archive(source_arg: str, archive_arg: str) -> int:
    raw_source = Path(source_arg)
    if is_reparse_point(raw_source):
        raise ValueError("source directory must not be a symlink or junction")
    source = raw_source.resolve(strict=True)
    if not source.is_dir():
        raise ValueError("source path is not a directory")

    raw_archive = Path(archive_arg)
    if is_reparse_point(raw_archive):
        raise ValueError("archive destination must not be a symlink or junction")
    archive = raw_archive.resolve(strict=False)
    if archive == source or source in archive.parents:
        raise ValueError("archive must be outside the source directory")
    archive.parent.mkdir(parents=True, exist_ok=True)

    files: list[Path] = []
    for path in sorted(source.rglob("*")):
        if is_reparse_point(path):
            raise ValueError(f"symlink or junction is not allowed in package: {path}")
        if not path.is_file():
            continue
        resolved = path.resolve(strict=True)
        try:
            resolved.relative_to(source)
        except ValueError as error:
            raise ValueError(f"package path escapes source directory: {path}") from error
        files.append(path)

    if not files:
        raise ValueError("refusing to create an empty package")

    # Stage in the destination directory so publication stays on the same
    # filesystem. A failed read, compression, close or replacement leaves any
    # previously published archive untouched.
    fd, temporary_name = tempfile.mkstemp(prefix=f".{archive.name}.", suffix=".tmp", dir=archive.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(fd, "w+b") as staged:
            with zipfile.ZipFile(
                staged,
                mode="w",
                compression=zipfile.ZIP_DEFLATED,
                compresslevel=9,
                allowZip64=True,
            ) as output:
                for path in files:
                    output.write(path, path.relative_to(source).as_posix())
            staged.flush()
            os.fsync(staged.fileno())

        os.replace(temporary, archive)
    finally:
        temporary.unlink(missing_ok=True)

    print(f"Created {archive} with {len(files)} files ({archive.stat().st_size} bytes)")
    return len(files)


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print("Usage: create_remote_mcp_zip.py SOURCE_DIR ARCHIVE_PATH", file=sys.stderr)
        return 2
    try:
        create_archive(argv[1], argv[2])
    except (OSError, ValueError, zipfile.BadZipFile) as error:
        print(f"Package creation failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
