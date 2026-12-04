"""Private, authenticated workbench entry point for the SSH deployment."""

import hashlib
import hmac
import os
from pathlib import Path
import re
import stat

from flask import Response, request

from .api import create_app


def create_service():
    path = Path(os.environ["IVIF_AUTH_HASH_FILE"])
    info = path.stat()
    if info.st_uid != os.getuid() or not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077:
        raise RuntimeError("Workbench authentication file must be private and owned by the service user")
    record = path.read_text(encoding="ascii").strip()
    username, separator, expected = record.partition(":")
    if not separator:
        username, expected = "ivif", record
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", username):
        raise RuntimeError("Workbench authentication file contains an invalid username")
    if not re.fullmatch(r"[0-9a-f]{64}", expected):
        raise RuntimeError("Workbench authentication file must contain a SHA-256 digest")
    app = create_app()

    @app.before_request
    def authenticate():
        auth = request.authorization
        if auth and auth.type == "basic" and auth.username == username and auth.password:
            digest = hashlib.sha256(auth.password.encode("utf-8")).hexdigest()
            if hmac.compare_digest(expected, digest):
                return None
        return Response("Authentication required.\n", 401,
                        {"WWW-Authenticate": 'Basic realm="IVIF Workbench"', "Cache-Control": "no-store"})

    return app
