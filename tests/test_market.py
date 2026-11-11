import asyncio
import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.app.config import Settings
from backend.app.main import create_app
from backend.app.market import Market, MarketError, NY
from backend.app.storage import Store
from backend.app.stream import StreamHub

ASSETS = [
    {"symbol": "AAPL", "name": "Apple Inc.", "exchange": "NASDAQ", "status": "active", "class": "us_equity"},
    {"symbol": "MSFT", "name": "Microsoft Corporation", "exchange": "NASDAQ", "status": "active", "class": "us_equity"},
    {"symbol": "QQQ", "name": "Invesco QQQ Trust", "exchange": "NASDAQ", "status": "active", "class": "us_equity"},
    {"symbol": "IBM", "name": "IBM", "exchange": "NYSE", "status": "active", "class": "us_equity"},
    {"symbol": "DEAD", "name": "Inactive", "exchange": "NASDAQ", "status": "inactive", "class": "us_equity"},
]


def settings(tmp_path):
    return Settings(_env_file=None, apca_api_key_id="test-key", apca_api_secret_key="test-secret", data_dir=tmp_path)


def handler(request):
    if request.url.path == "/v2/assets":
        return httpx.Response(200, json=ASSETS)
    if request.url.path == "/v2/stocks/snapshots":
        return httpx.Response(200, json={"AAPL": {
            "latestTrade": {"p": 105, "t": "2026-01-02T16:00:00Z"},
            "prevDailyBar": {"c": 100}, "dailyBar": {"o": 101, "h": 106, "l": 99, "v": 4500},
        }})
    if request.url.path == "/v2/clock":
        return httpx.Response(200, json={"timestamp": "2026-01-02T16:00:00Z", "is_open": True,
                                         "next_open": "2026-01-05T14:30:00Z", "next_close": "2026-01-02T21:00:00Z"})
    raise AssertionError(f"Unexpected path: {request.url.path}")


def test_api_nasdaq_filter_and_snapshot_values(tmp_path):
    with TestClient(create_app(settings(tmp_path), httpx.MockTransport(handler))) as client:
        assert client.get("/api/health").json()["configured"]
        assets = client.get("/api/assets?q=apple").json()
        assert [a["symbol"] for a in assets["assets"]] == ["AAPL"]
        assert assets["total"] == 3
        assert client.get("/api/assets/IBM").status_code == 404
        assert client.get("/api/assets/DEAD").status_code == 404
        assert client.get("/api/snapshots?symbols=IBM").status_code == 404
        assert client.get("/api/stocks/IBM/bars").status_code == 404
        assert client.post("/api/watchlist", json={"symbol": "IBM"}).status_code == 404
        assert client.post("/api/watchlist", json={"symbol": "../AAPL"}).status_code == 422
        result = client.get("/api/snapshots?symbols=AAPL,MSFT").json()
        assert result["snapshots"]["AAPL"]["change_percent"] == 5
        assert result["snapshots"]["MSFT"]["price"] is None
        assert client.get("/api/clock").json()["is_open"]
        assert client.get("/api/stocks/AAPL/bars?range=INVALID").status_code == 422


def test_watchlist_survives_restart_and_origin_guard(tmp_path):
    app_settings = settings(tmp_path)
    with TestClient(create_app(app_settings, httpx.MockTransport(handler))) as client:
        response = client.post("/api/watchlist", json={"symbol": "aapl"}, headers={"Origin": "https://evil.example"})
        assert response.status_code == 403
        assert client.delete("/api/watchlist/AAPL").status_code == 200
    with TestClient(create_app(app_settings, httpx.MockTransport(handler))) as client:
        assert "AAPL" not in client.get("/api/watchlist").json()["symbols"]
        assert client.post("/api/watchlist", json={"symbol": "aapl"}).status_code == 200
        assert client.get("/api/watchlist").json()["symbols"].count("AAPL") == 1


async def test_history_pagination_cache_and_feed(tmp_path):
    calls = []
    stamp = datetime.now(UTC).replace(hour=16, minute=0, second=0, microsecond=0)

    def upstream(request):
        if request.url.path == "/v2/assets":
            return httpx.Response(200, json=ASSETS)
        calls.append(request)
        page = request.url.params.get("page_token")
        day = stamp - timedelta(days=1 if page is None else 0)
        return httpx.Response(200, json={"bars": [{"t": day.isoformat(), "o": 100, "h": 110,
            "l": 90, "c": 105, "v": 500}], "next_page_token": "page2" if page is None else None})

    store = Store(tmp_path)
    async with httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as client:
        market = Market(settings(tmp_path), store, client)
        result = await market.bars("AAPL", "1M")
        assert len(result["bars"]) == 2
        assert result["bars"][0]["time"] < result["bars"][1]["time"]
        assert all(r.url.params["feed"] == "iex" for r in calls)
        assert all(r.url.params["adjustment"] == "split" for r in calls)
        assert await market.bars("AAPL", "1M") == result
        assert len(calls) == 2
        store.invalidate_history("AAPL")
        assert store.get("bars:AAPL:1M", 45) is None
    store.close()


async def test_intraday_regular_session_filter_and_latest_session(tmp_path):
    day = datetime.now(NY).replace(hour=9, minute=30, second=0, microsecond=0)
    stamps = [day - timedelta(days=1), day - timedelta(minutes=1), day,
              day.replace(hour=15, minute=59), day.replace(hour=16, minute=0)]

    def upstream(request):
        if request.url.path == "/v2/assets":
            return httpx.Response(200, json=ASSETS)
        return httpx.Response(200, json={"bars": [{"t": d.isoformat(), "o": 1, "h": 2,
            "l": 1, "c": 2, "v": 50} for d in stamps], "next_page_token": None})

    store = Store(tmp_path)
    async with httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as client:
        result = await Market(settings(tmp_path), store, client).bars("AAPL", "1D")
        assert len(result["bars"]) == 2
        assert result["bars"][0]["time"] == int(day.timestamp())
    store.close()


async def test_auth_errors_do_not_expose_keys(tmp_path):
    store = Store(tmp_path)
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(403))) as client:
        market = Market(settings(tmp_path), store, client)
        with pytest.raises(MarketError) as failure:
            await market.catalog()
        assert "test-secret" not in failure.value.message
        assert "credentials" in failure.value.message
    store.close()


async def test_stream_limit_fanout_and_unsubscribe_order(tmp_path):
    store = Store(tmp_path)
    store.save_watchlist([])
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        market = Market(settings(tmp_path), store, client)
        hub = StreamHub(market, store)
        first, second = await hub.register("AAPL"), await hub.register("MSFT")
        assert hub.desired() == {"AAPL", "MSFT"}
        first.get_nowait(); second.get_nowait()
        hub.broadcast({"type": "test"})
        assert (await first.get())["type"] == (await second.get())["type"] == "test"
        for _ in range(110):
            hub.broadcast({"type": "bounded"})
        assert first.qsize() == 100
        hub.watchlist = [f"S{i}" for i in range(30)]
        with pytest.raises(MarketError):
            await hub.register("QQQ")
        await hub.unregister(first)
        await hub.unregister(second)
        hub.watchlist = ["MSFT"]
        hub.subscribed = {"AAPL"}
        sent = []

        class Socket:
            async def send(self, payload):
                import json
                sent.append(json.loads(payload))

        await hub._sync(Socket())
        assert [message["action"] for message in sent] == ["unsubscribe", "subscribe"]
        assert sent[1]["trades"] == ["MSFT"]
        assert "updatedBars" in sent[1]
    store.close()


def test_websocket_rejects_non_nasdaq(tmp_path):
    with TestClient(create_app(settings(tmp_path), httpx.MockTransport(handler))) as client:
        with client.websocket_connect("/api/stream?symbol=IBM") as socket:
            assert socket.receive_json()["type"] == "error"
        with client.websocket_connect("/api/stream?symbol=AAPL") as socket:
            assert socket.receive_json()["type"] == "status"


def test_empty_cache_and_missing_configuration(tmp_path):
    config = Settings(_env_file=None, apca_api_key_id="", apca_api_secret_key="", data_dir=tmp_path)
    with TestClient(create_app(config, httpx.MockTransport(handler))) as client:
        assert not client.get("/api/health").json()["configured"]
        response = client.get("/api/assets")
        assert response.status_code == 503
        assert ".env" in response.json()["detail"]


@pytest.mark.parametrize("code, expected", [(402, "credentials"), (405, "symbol limit"), (406, "already in use")])
def test_provider_stream_error_codes(code, expected):
    with pytest.raises(MarketError, match=expected):
        StreamHub._raise_error({"T": "error", "code": code, "msg": "provider detail"})


async def test_stream_authentication_and_trade_delivery_to_multiple_clients(tmp_path, monkeypatch):
    """Exercise the upstream receive loop through both downstream queues, even off-hours."""
    store = Store(tmp_path)
    store.save_watchlist(["AAPL"])
    sent = []
    tick = {"T": "t", "S": "AAPL", "p": 105.5, "t": "2026-01-02T16:00:01Z"}
    frames = asyncio.Queue()
    for frame in [
        [{"T": "success", "msg": "connected"}],
        [{"T": "success", "msg": "authenticated"}],
        [{"T": "subscription", "trades": ["AAPL"]}],
        [tick],
    ]:
        frames.put_nowait(json.dumps(frame))

    class Connection:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def send(self, data):
            sent.append(json.loads(data))

        async def recv(self):
            return await frames.get()

    connections = []

    def connect_once(url, **kwargs):
        connections.append(url)
        return Connection()

    monkeypatch.setattr("backend.app.stream.connect", connect_once)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        hub = StreamHub(Market(settings(tmp_path), store, client), store)
        first = await hub.register("AAPL")
        second = await hub.register("AAPL")
        hub.start()
        try:
            async with asyncio.timeout(2):
                for queue in (first, second):
                    while True:
                        message = await queue.get()
                        if message["type"] == "market":
                            assert message["event"] == tick
                            break
            assert connections == ["wss://stream.data.alpaca.markets/v2/iex"]
            assert [m["action"] for m in sent] == ["auth", "subscribe"]
            assert sent[1]["trades"] == ["AAPL"]
            assert hub.state == "connected"
            assert hub.last_event is not None
        finally:
            await hub.stop()
    store.close()
