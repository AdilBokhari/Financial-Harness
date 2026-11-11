"""One upstream IEX connection, shared by all local browser clients."""

import asyncio
import contextlib
import json
from datetime import UTC, datetime

from websockets.asyncio.client import connect

from .market import Market, MarketError
from .storage import Store


class StreamHub:
    LIMIT = 30

    def __init__(self, market: Market, store: Store):
        self.market, self.store = market, store
        self.clients: dict[asyncio.Queue, str] = {}
        self.watchlist = store.watchlist()
        self.state = "connecting"
        self.message = "Connecting to Alpaca IEX…"
        self.last_event: str | None = None
        self.subscribed: set[str] = set()
        self._task: asyncio.Task | None = None
        self._lock = asyncio.Lock()
        self.latest: dict[str, dict] = {}

    def status(self):
        return {
            "type": "status", "state": self.state, "message": self.message,
            "last_event": self.last_event, "symbols": sorted(self.subscribed),
            "limit": self.LIMIT, "feed": "iex",
        }

    def broadcast(self, data: dict):
        for queue in list(self.clients):
            if queue.full():
                with contextlib.suppress(asyncio.QueueEmpty):
                    queue.get_nowait()
            queue.put_nowait(data)

    def set_status(self, state: str, message: str):
        self.state, self.message = state, message
        self.broadcast(self.status())

    def desired(self) -> set[str]:
        return set(self.watchlist) | set(self.clients.values())

    async def register(self, symbol: str) -> asyncio.Queue:
        await self.market.asset(symbol)
        async with self._lock:
            if len(self.desired() | {symbol}) > self.LIMIT:
                raise MarketError("All 30 live slots are in use. Remove a watchlist symbol or close another stock tab.", 409)
            queue: asyncio.Queue = asyncio.Queue(maxsize=100)
            self.clients[queue] = symbol
            queue.put_nowait(self.status())
            for event in self.latest.get(symbol, {}).values():
                queue.put_nowait(event)
            return queue

    async def unregister(self, queue: asyncio.Queue):
        async with self._lock:
            self.clients.pop(queue, None)

    async def add(self, symbol: str):
        await self.market.asset(symbol)
        async with self._lock:
            if symbol not in self.watchlist:
                # Reserve one slot for browsing a symbol outside the watchlist.
                if len(self.watchlist) >= 29 or len(self.desired() | {symbol}) > self.LIMIT:
                    raise MarketError("Live symbol limit reached. Remove a watchlist symbol first (maximum 29 saved).", 409)
                self.watchlist.append(symbol)
                self.store.save_watchlist(self.watchlist)
            self.broadcast({"type": "watchlist", "symbols": self.watchlist})
            return self.watchlist

    async def remove(self, symbol: str):
        async with self._lock:
            self.watchlist = [s for s in self.watchlist if s != symbol]
            self.store.save_watchlist(self.watchlist)
            self.broadcast({"type": "watchlist", "symbols": self.watchlist})
            return self.watchlist

    def start(self):
        self._task = asyncio.create_task(self.run())

    async def stop(self):
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task

    async def _sync(self, socket):
        wanted = self.desired()
        channels = ("trades", "quotes", "bars", "updatedBars", "dailyBars")
        # Unsubscribe first so replacing a symbol never briefly exceeds 30.
        removed = self.subscribed - wanted
        if removed:
            await socket.send(json.dumps({"action": "unsubscribe", **{k: sorted(removed) for k in channels}}))
        added = wanted - self.subscribed
        if added:
            await socket.send(json.dumps({"action": "subscribe", **{k: sorted(added) for k in channels}}))
        self.subscribed = wanted

    async def run(self):
        delay = 2
        while True:
            try:
                catalog = await self.market.catalog()
                valid = [s for s in self.watchlist if s in catalog]
                if valid != self.watchlist:
                    self.watchlist = valid
                    self.store.save_watchlist(valid)
                self.set_status("connecting", "Connecting to Alpaca IEX…")
                async with connect(
                    "wss://stream.data.alpaca.markets/v2/iex", open_timeout=15,
                    ping_interval=20, ping_timeout=20, max_queue=256,
                ) as socket:
                    self.subscribed = set()
                    await socket.send(json.dumps({
                        "action": "auth", "key": self.market.settings.apca_api_key_id.get_secret_value(),
                        "secret": self.market.settings.apca_api_secret_key.get_secret_value(),
                    }))
                    async with asyncio.timeout(15):
                        authenticated = False
                        while not authenticated:
                            for event in json.loads(await socket.recv()):
                                self._raise_error(event)
                                if event.get("T") == "success" and event.get("msg") == "authenticated":
                                    authenticated = True
                    await self._sync(socket)
                    # With no watchlist/clients there is no subscription acknowledgement to await.
                    if not self.subscribed:
                        self.set_status("connected", "IEX connected. Add a Nasdaq listing to start streaming.")
                    while True:
                        await self._sync(socket)
                        try:
                            payload = await asyncio.wait_for(socket.recv(), timeout=1)
                        except TimeoutError:
                            continue
                        for event in json.loads(payload):
                            self._raise_error(event)
                            kind = event.get("T")
                            if kind == "subscription":
                                delay = 2
                                self.set_status("connected", "Receiving Alpaca IEX. Prices update when trades occur.")
                            elif kind in ("t", "q", "b", "u", "d") and event.get("S") in self.desired():
                                if kind in ("b", "u", "d"):
                                    # Refresh official aggregates, rather than inventing candles from ticks.
                                    self.store.invalidate_history(event["S"])
                                self.last_event = datetime.now(UTC).isoformat()
                                data = {"type": "market", "event": event, "received_at": self.last_event}
                                self.latest.setdefault(event["S"], {})[kind] = data
                                self.broadcast(data)
                        # Bound memory when users browse many different listings.
                        self.latest = {s: v for s, v in self.latest.items() if s in self.desired()}
            except asyncio.CancelledError:
                raise
            except MarketError as exc:
                self.set_status("error", exc.message)
            except Exception:
                # Never expose websocket authentication frames or credentials in exceptions/logs.
                self.set_status("reconnecting", "IEX connection interrupted. Reconnecting automatically…")
            self.subscribed = set()
            await asyncio.sleep(delay)
            delay = min(delay * 2, 60)

    @staticmethod
    def _raise_error(event: dict):
        if event.get("T") != "error":
            return
        messages = {
            402: "Alpaca rejected the API credentials. Check .env and restart.",
            403: "Alpaca reports the stream is already authenticated. Reconnecting…",
            404: "IEX authentication timed out. Retrying…",
            405: "Alpaca's live symbol limit was reached. Remove some symbols.",
            406: "Alpaca's stream is already in use. Close other apps using this API key.",
            407: "The IEX consumer fell behind. Reconnecting…",
            409: "This Alpaca account does not permit the IEX feed.",
        }
        raise MarketError(messages.get(event.get("code"), "Alpaca returned a streaming error. Retrying…"))
