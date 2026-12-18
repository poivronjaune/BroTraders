"""Which requests the backend accepts (M0-T5).

Listening on this computer only is not enough: any web page open in your browser
can send requests to it. Two checks, applied before any endpoint:

* ``Host`` must name this computer. This stops a web site from reaching the
  backend by pointing its own domain name at 127.0.0.1 (DNS rebinding).
* A request that changes something must carry the ``Origin`` of a configured
  web client. Browsers set this header themselves; a page cannot fake it.

These checks protect against web pages, not against other programs on this
computer, which can send any header (and could edit the settings file anyway).
Access from other computers needs authentication first (PRD 4).
"""

import logging

from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

# Methods that only read. Anything else counts as a change.
READ_METHODS = ("GET", "HEAD", "OPTIONS")

log = logging.getLogger(__name__)


class LocalOnly:
    def __init__(self, app: ASGIApp, port: int, web_origins: list[str]):
        self.app = app
        self.hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        if port == 80:
            self.hosts |= {"127.0.0.1", "localhost"}
        self.origins = set(web_origins)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return

        headers = Headers(scope=scope)
        hosts = headers.getlist("host")
        origins = headers.getlist("origin")
        # A WebSocket is not covered by the browser's cross-origin rules,
        # so opening one is checked like a change.
        changes = scope["type"] == "websocket" or scope["method"] not in READ_METHODS

        if len(hosts) != 1 or hosts[0].lower() not in self.hosts:
            status, message = 400, "The request is not addressed to this computer"
        elif changes and (len(origins) != 1 or origins[0] not in self.origins):
            status, message = 403, "Changes are accepted from the web client only"
        else:
            await self.app(scope, receive, send)
            return

        log.warning(
            "Refused %s %r: %s (host %r, origin %r)",
            scope.get("method", "WEBSOCKET"),
            scope["path"],
            message,
            hosts,
            origins,
        )
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})
            return
        response = JSONResponse({"error": message, "problems": []}, status)
        await response(scope, receive, send)
