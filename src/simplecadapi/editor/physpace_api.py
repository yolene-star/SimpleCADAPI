"""Expose only explicit chat operations to the editor served on loopback."""

import asyncio
import json
import sqlite3

from starlette.responses import JSONResponse, StreamingResponse
from starlette.routing import Route

from .physpace import CloudError
from .direct_chat import DirectChat


def stream_lines(client, body):
    try:
        for chunk in client.stream(body):
            yield json.dumps(chunk, ensure_ascii=False) + "\n"
    except (CloudError, ValueError, sqlite3.Error) as exc:
        yield json.dumps({"error": str(exc) if isinstance(exc, CloudError) else "INVALID_REQUEST"}) + "\n"


def routes(client):
    async def handle(request):
        def fail(code, status):
            return JSONResponse(
                {"error": code},
                status_code=status,
                headers={"Cache-Control": "no-store"},
            )

        if client is None:
            return fail("NOT_CONFIGURED", 503)
        if (
            request.url.hostname not in {"localhost", "127.0.0.1", "::1"}
            or request.headers.get("origin")
            != "http://" + request.headers.get("host", "")
            or request.headers.get("x-sca-chat") != "1"
            or request.headers.get("sec-fetch-site", "same-origin") != "same-origin"
        ):
            return fail("LOCAL_ONLY", 403)
        try:
            body = await request.json()
            if not isinstance(body, dict):
                return fail("INVALID_REQUEST", 400)
            if request.path_params["action"] == "stream" and isinstance(client, DirectChat):
                return StreamingResponse(stream_lines(client, body), media_type="application/x-ndjson",
                                         headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})
            result = await asyncio.to_thread(
                client.execute, request.path_params["action"], body
            )
            return JSONResponse(result, headers={"Cache-Control": "no-store"})
        except ValueError:
            return fail("INVALID_REQUEST", 400)
        except CloudError as error:
            return fail(str(error), 502)

    return [Route("/api/physpace/{action}", handle, methods=["POST"])]
