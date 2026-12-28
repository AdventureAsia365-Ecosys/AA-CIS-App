"""The API document is built in a worker thread, once, and the event loop keeps running meanwhile."""
import asyncio
import json
import threading

from fastapi import FastAPI

from api.core.openapi_doc import openapi_response


def _app(build):
    app = FastAPI()
    app.openapi = build
    return app


def test_the_loop_runs_while_the_document_is_built():
    released = threading.Event()

    def build():
        # Only the event loop can release this: a build on the loop would time out here.
        assert released.wait(5), "the event loop was blocked by the build"
        return {"openapi": "3.1.0", "paths": {}}

    async def run():
        task = asyncio.create_task(openapi_response(_app(build)))
        await asyncio.sleep(0.01)
        released.set()
        return await task

    res = asyncio.run(run())
    assert res.media_type == "application/json"
    assert json.loads(res.body) == {"openapi": "3.1.0", "paths": {}}


def test_concurrent_and_later_requests_share_one_build():
    calls = []

    def build():
        calls.append(threading.current_thread() is threading.main_thread())
        return {"title": "Đà Nẵng"}

    async def run():
        app = _app(build)
        first = await asyncio.gather(*(openapi_response(app) for _ in range(5)))
        return [*first, await openapi_response(app)]

    bodies = {r.body for r in asyncio.run(run())}
    assert calls == [False]
    assert bodies == {'{"title":"Đà Nẵng"}'.encode()}


def test_a_failed_build_is_not_kept():
    state = {"n": 0}

    def build():
        state["n"] += 1
        if state["n"] == 1:
            raise RuntimeError("first build fails")
        return {}

    async def run():
        app = _app(build)
        try:
            await openapi_response(app)
        except RuntimeError:
            pass
        return await openapi_response(app)

    assert asyncio.run(run()).body == b"{}"
