"""The API document (OpenAPI JSON), built once per process and off the event loop.

``app.openapi()`` walks every route and model in pure Python: 5.5 s on the Dev task. On the event loop that stopped
every other request for that long, once after each deploy (28/12/2026: the CRM's 5 s call to CIS timed out meanwhile).
A worker thread does the build and the encoding, so other requests keep being served while it runs; later requests get
the bytes.
"""
from __future__ import annotations

import asyncio
import json

from fastapi import FastAPI
from fastapi.encoders import jsonable_encoder
from fastapi.responses import Response

_CACHE = "openapi_doc_bytes"
_LOCK = "openapi_doc_lock"


def _build(app: FastAPI) -> bytes:
    return json.dumps(jsonable_encoder(app.openapi()), ensure_ascii=False, separators=(",", ":")).encode("utf-8")


async def openapi_response(app: FastAPI) -> Response:
    """The document as JSON. Requests that arrive during the first build wait for it; none starts a second one."""
    body = getattr(app.state, _CACHE, None)
    if body is None:
        # No await between the read and the write, so two requests always share one lock.
        lock = getattr(app.state, _LOCK, None)
        if lock is None:
            lock = asyncio.Lock()
            setattr(app.state, _LOCK, lock)
        async with lock:
            body = getattr(app.state, _CACHE, None)
            if body is None:
                body = await asyncio.to_thread(_build, app)
                setattr(app.state, _CACHE, body)
    return Response(content=body, media_type="application/json")
