"""Private, authenticated workbench entry point for the SSH deployment."""

import hashlib
import hmac
import os
from pathlib import Path
import re
import stat

from flask import Response, request

from .api import create_app
from .fleet import NODE_ID, allowed_origins, verify_node_token


def create_service():
    path = Path(os.environ["IVIF_AUTH_HASH_FILE"])
    info = path.stat()
    if (not stat.S_ISREG(info.st_mode) or
            (hasattr(os, "getuid") and (info.st_uid != os.getuid() or info.st_mode & 0o077))):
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

    origins = allowed_origins()

    @app.before_request
    def authenticate():
        origin = request.headers.get("Origin")
        if origin and origin.rstrip("/") not in origins:
            return Response("Origin is not allowed.\n", 403, {"Cache-Control": "no-store"})
        if request.method == "OPTIONS":
            if not origin:
                return Response("Origin is required.\n", 403, {"Cache-Control": "no-store"})
            return Response(status=204)
        auth = request.authorization
        if auth and auth.type == "basic" and auth.username == username and auth.password:
            digest = hashlib.sha256(auth.password.encode("utf-8")).hexdigest()
            if hmac.compare_digest(expected, digest):
                return None
        if auth and auth.type == "bearer":
            # Browsers omit Origin on same-origin GETs. Bind that request to
            # the URL's own origin so the primary node can accept its own
            # short-lived token without weakening the cross-origin checks.
            token_origin = origin or request.host_url.rstrip("/")
            if verify_node_token(auth.token, NODE_ID, token_origin):
                return None
            # A rejected fetch token must not trigger the browser's native
            # Basic Auth dialog. The UI can refresh its short-lived token.
            return Response('{"error":"Node access token expired or invalid","code":"node_token_invalid"}\n', 403,
                            {"Content-Type": "application/json", "Cache-Control": "no-store"})
        headers = {"Cache-Control": "no-store"}
        if not request.path.startswith("/api/"):
            headers["WWW-Authenticate"] = 'Basic realm="IVIF Workbench"'
        return Response('{"error":"Authentication required"}\n' if request.path.startswith("/api/")
                        else "Authentication required.\n", 401, headers |
                        ({"Content-Type": "application/json"} if request.path.startswith("/api/") else {}))

    @app.after_request
    def cors(response):
        origin = request.headers.get("Origin")
        if origin and origin.rstrip("/") in origins:
            response.headers["Access-Control-Allow-Origin"] = origin
            response.headers["Access-Control-Allow-Headers"] = "Authorization, Content-Type, Idempotency-Key"
            response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
            response.headers["Access-Control-Max-Age"] = "600"
            response.headers["Vary"] = "Origin"
        return response

    return app
