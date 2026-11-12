import asyncio
import contextlib
from contextlib import asynccontextmanager
from urllib.parse import urlparse

import httpx
from fastapi import FastAPI, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .assistant_api import router as assistant_router
from .auth import COOKIE, Accounts, current_session, current_user_id
from .auth import router as auth_router
from .config import ROOT, Settings
from .harness import Harness
from .jobs import JobService
from .jobs_api import router as jobs_router
from .market import Market, MarketError, symbol_key
from .mcp_server import make_mcp
from .research import Research
from .sec import SEC
from .storage import Store
from .stream import StreamHub


def create_app(settings: Settings | None = None, transport=None, harness_provider=None, mcp_client_factory=None) -> FastAPI:
    settings = settings or Settings()
    server = make_mcp(lambda: app.state.research, lambda: app.state.jobs, current_user_id.get)
    mcp_app = server.streamable_http_app(streamable_http_path="/", json_response=True, stateless_http=True)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        store = Store(settings.data_dir)
        async with httpx.AsyncClient(timeout=20, transport=transport) as client:
            app.state.store = store
            app.state.market = Market(settings, store, client)
            app.state.hub = StreamHub(app.state.market, store)
            app.state.research = Research(app.state.market, SEC(settings, store, client))
            app.state.jobs = JobService(settings, store, app.state.market)
            app.state.accounts = Accounts(store)
            app.state.harness = Harness(settings, store, client_factory=mcp_client_factory, provider=harness_provider)
            app.state.mcp = server
            app.state.research_tasks = set()
            app.state.turn_tasks = {}
            # Mock-transport integration tests do not open an external websocket.
            if transport is None:
                app.state.hub.start()
            async with server.session_manager.run():
                try:
                    yield
                finally:
                    for task in list(app.state.research_tasks):
                        task.cancel()
                    if app.state.research_tasks:
                        await asyncio.gather(*app.state.research_tasks, return_exceptions=True)
                    await app.state.harness.close()
                    await app.state.hub.stop()
        store.close()

    app = FastAPI(title="Meridian Nasdaq Research", version="0.3.0", lifespan=lifespan)
    app.include_router(assistant_router)
    app.include_router(jobs_router)
    app.include_router(auth_router)
    app.mount("/mcp", mcp_app)

    @app.exception_handler(MarketError)
    async def market_error(_request: Request, exc: MarketError):
        return JSONResponse(status_code=exc.status, content={"detail": exc.message})

    @app.middleware("http")
    async def local_mutations(request: Request, call_next):
        if request.method in ("POST", "PUT", "PATCH", "DELETE"):
            origin = request.headers.get("origin")
            if origin and urlparse(origin).hostname not in ("localhost", "127.0.0.1", "::1"):
                return JSONResponse(status_code=403, content={"detail": "Local access only."})
            if request.headers.get("sec-fetch-site") == "cross-site":
                return JSONResponse(status_code=403, content={"detail": "Cross-site requests are not permitted."})
            if origin and (urlparse(origin).port or (443 if urlparse(origin).scheme == "https" else 80)) != (request.url.port or (443 if request.url.scheme == "https" else 80)):
                return JSONResponse(status_code=403, content={"detail": "Use the app's own login page."})
        path = request.url.path
        protected = (path == "/api/conversations" or path.startswith("/api/conversations/")
                     or path == "/api/analyses" or path.startswith("/api/analyses/")
                     or path == "/mcp" or path.startswith("/mcp/"))
        token = request.cookies.get(COOKIE)
        if path.startswith("/mcp") and request.headers.get("authorization", "").startswith("Bearer "):
            token = request.headers["authorization"][7:]
        user = request.app.state.accounts.user(token) if protected else None
        if protected and user is None:
            return JSONResponse(status_code=401, content={"detail": "Please log in to continue."},
                                headers={"Cache-Control": "no-store"})
        request.state.user = user
        user_context = current_user_id.set(user["id"] if user else None)
        session_context = current_session.set(token if user else None)
        try:
            response = await call_next(request)
        finally:
            current_user_id.reset(user_context)
            current_session.reset(session_context)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/api/health")
    async def health():
        return {"ok": True, "configured": settings.configured, "feed": "iex", "version": "0.3.0"}

    @app.get("/api/status")
    async def status(request: Request):
        market, hub = request.app.state.market, request.app.state.hub
        return {**hub.status(), "configured": settings.configured,
                "catalog_stale": market.catalog_stale, "catalog_error": market.catalog_error}

    @app.get("/api/assets")
    async def assets(request: Request, q: str = Query("", max_length=100), limit: int = Query(20, ge=1, le=50)):
        market = request.app.state.market
        catalog = await market.catalog()
        query = q.strip().upper()
        matches = [a for a in catalog.values() if query in a["symbol"] or query in a["name"].upper()]
        matches.sort(key=lambda a: (a["symbol"] != query, not a["symbol"].startswith(query), a["symbol"]))
        return {"assets": matches[:limit], "total": len(catalog), "exchange": "NASDAQ", "stale": market.catalog_stale}

    @app.get("/api/assets/{symbol}")
    async def asset(request: Request, symbol: str):
        return await request.app.state.market.asset(symbol)

    @app.get("/api/clock")
    async def clock(request: Request):
        return await request.app.state.market.clock()

    @app.get("/api/snapshots")
    async def snapshots(request: Request, symbols: str = Query("", max_length=500)):
        return await request.app.state.market.snapshots([s for s in symbols.split(",") if s.strip()])

    @app.get("/api/stocks/{symbol}/bars")
    async def bars(request: Request, symbol: str, range: str = Query("1M")):
        return await request.app.state.market.bars(symbol, range)

    async def watchlist_result(request: Request):
        catalog = await request.app.state.market.catalog()
        return {"symbols": request.app.state.hub.watchlist,
                "assets": [catalog[s] for s in request.app.state.hub.watchlist if s in catalog], "limit": 29}

    @app.get("/api/watchlist")
    async def watchlist(request: Request):
        return await watchlist_result(request)

    class AddSymbol(BaseModel):
        symbol: str = Field(min_length=1, max_length=15)

    @app.post("/api/watchlist")
    async def add_watchlist(request: Request, body: AddSymbol):
        await request.app.state.hub.add(symbol_key(body.symbol))
        return await watchlist_result(request)

    @app.delete("/api/watchlist/{symbol}")
    async def remove_watchlist(request: Request, symbol: str):
        await request.app.state.hub.remove(symbol_key(symbol))
        return await watchlist_result(request)

    @app.websocket("/api/stream")
    async def stream(socket: WebSocket, symbol: str = "AAPL"):
        origin = socket.headers.get("origin")
        if origin and urlparse(origin).hostname not in ("localhost", "127.0.0.1", "::1"):
            await socket.close(code=1008)
            return
        await socket.accept()
        hub = socket.app.state.hub
        try:
            queue = await hub.register(symbol_key(symbol))
        except MarketError as exc:
            await socket.send_json({"type": "error", "message": exc.message})
            await socket.close(code=1008)
            return

        async def sender():
            while True:
                try:
                    data = await asyncio.wait_for(queue.get(), timeout=15)
                except TimeoutError:
                    data = {"type": "heartbeat", "status": hub.status()}
                await socket.send_json(data)

        async def receiver():
            while True:
                await socket.receive_text()

        tasks = [asyncio.create_task(sender()), asyncio.create_task(receiver())]
        try:
            done, _pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            for task in tasks:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError, WebSocketDisconnect, RuntimeError):
                    await task
            await hub.unregister(queue)

    dist = ROOT / "frontend" / "dist"
    if dist.is_dir():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="static-assets")

        @app.get("/favicon.svg", include_in_schema=False)
        async def favicon():
            return FileResponse(dist / "favicon.svg")

        @app.get("/", include_in_schema=False)
        async def index():
            return FileResponse(dist / "index.html", headers={"Cache-Control": "no-cache"})

    return app


app = create_app()
