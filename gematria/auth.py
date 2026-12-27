"""ASGI middleware: every HTTP request must carry `Authorization: Bearer <API_KEY>`."""
import hmac
import json
import os


class RequireKey:
    def __init__(self, app, key: str | None = None):
        self.app = app
        key = key or os.environ.get("API_KEY", "")
        if not key:
            raise RuntimeError("API_KEY is not set; refusing to start without a key.")
        self.key = key.encode()

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan" or (scope["type"] == "http" and self._allowed(scope)):
            return await self.app(scope, receive, send)
        if scope["type"] != "http":
            return await send({"type": "websocket.close", "code": 1008})
        body = json.dumps({"error": "Missing or wrong key. Send the header: Authorization: Bearer <key>"}).encode()
        await send({"type": "http.response.start", "status": 401, "headers": [
            (b"content-type", b"application/json"), (b"www-authenticate", b"Bearer"),
            (b"content-length", str(len(body)).encode())]})
        await send({"type": "http.response.body", "body": body})

    def _allowed(self, scope) -> bool:
        headers = [v for k, v in scope["headers"] if k == b"authorization"]
        if len(headers) != 1:
            return False
        scheme, _, token = headers[0].partition(b" ")
        return scheme.lower() == b"bearer" and hmac.compare_digest(token.strip(), self.key)
