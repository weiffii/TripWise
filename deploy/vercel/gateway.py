"""Доверяем публичному адресу только после проверки ключа прокси."""

import hmac
import os
import re

from starlette.responses import Response

from backend.main import app as tripwise

ORIGIN_TOKEN = os.environ["TRIPWISE_VERCEL_ORIGIN_TOKEN"].encode()
PUBLIC_HOST = re.compile(rb"[a-z0-9][a-z0-9.-]*\.vercel\.app")
PRIVATE_HEADERS = {
    b"host", b"x-tripwise-origin-token", b"x-tripwise-public-host",
    b"x-tripwise-client",
}


async def app(scope, receive, send):
    if scope["type"] != "http":
        await tripwise(scope, receive, send)
        return

    headers = dict(scope["headers"])
    host = headers.get(b"x-tripwise-public-host", b"")
    token = headers.get(b"x-tripwise-origin-token", b"")
    if not hmac.compare_digest(token, ORIGIN_TOKEN) or not PUBLIC_HOST.fullmatch(host):
        await Response(status_code=404)(scope, receive, send)
        return

    filtered = [(key, value) for key, value in scope["headers"] if key not in PRIVATE_HEADERS]
    scope = {
        **scope,
        "scheme": "https",
        "headers": [*filtered, (b"host", host)],
        "client": (headers.get(b"x-tripwise-client", b"unknown").decode("ascii", "ignore"), 0),
    }
    await tripwise(scope, receive, send)
