from fastapi import HTTPException
from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

MAX_PDF_BYTES = 15 * 1024 * 1024
MAX_UPLOAD_BODY_BYTES = MAX_PDF_BYTES + 1024 * 1024
LIMIT_MESSAGE = "The upload request is too large. PDFs must be 15 MB or smaller."


class UploadRequestLimit:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] != "http"
            or scope["method"] != "POST"
            or scope["path"].rstrip("/") != "/api/v1/documents/upload"
        ):
            await self.app(scope, receive, send)
            return

        content_length = Headers(scope=scope).get("content-length", "")
        if content_length.isascii() and content_length.isdecimal():
            digits = content_length.lstrip("0")
            limit = str(MAX_UPLOAD_BODY_BYTES)
            if len(digits) > len(limit) or (len(digits) == len(limit) and digits > limit):
                await JSONResponse({"detail": LIMIT_MESSAGE}, status_code=413)(scope, receive, send)
                return

        size = 0

        async def receive_limited() -> Message:
            nonlocal size
            message = await receive()
            if message["type"] == "http.request":
                size += len(message.get("body", b""))
                if size > MAX_UPLOAD_BODY_BYTES:
                    raise HTTPException(413, LIMIT_MESSAGE)
            return message

        await self.app(scope, receive_limited, send)
