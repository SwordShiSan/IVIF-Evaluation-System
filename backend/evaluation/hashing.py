"""Streaming hash helpers with the same API on Python 3.10 and newer."""

import hashlib


def file_digest(fileobj, digest="sha256"):
    """Hash a binary file object and return a hashlib-compatible digest object."""
    native = getattr(hashlib, "file_digest", None)
    if native is not None:
        return native(fileobj, digest)
    result = hashlib.new(digest)
    for chunk in iter(lambda: fileobj.read(1024 * 1024), b""):
        result.update(chunk)
    return result
