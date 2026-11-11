import asyncio
import re
import time
from collections import deque
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import httpx

from .config import Settings
from .indicators import with_indicators
from .storage import Store

NY = ZoneInfo("America/New_York")
RANGES = {
    "1D": ("1Min", 14, 0),
    "1W": ("15Min", 30, 7),
    "1M": ("1Day", 220, 31),
    "3M": ("1Day", 280, 93),
    "6M": ("1Day", 370, 186),
    "1Y": ("1Day", 550, 366),
}


class MarketError(Exception):
    def __init__(self, message: str, status: int = 502):
        self.message, self.status = message, status
        super().__init__(message)


def symbol_key(value: str) -> str:
    symbol = value.strip().upper()
    if not re.fullmatch(r"[A-Z][A-Z0-9.\-]{0,14}", symbol):
        raise MarketError("Enter a valid Nasdaq ticker symbol.", 422)
    return symbol


def normalize_bar(bar: dict) -> dict:
    return {
        "time": int(datetime.fromisoformat(bar["t"].replace("Z", "+00:00")).timestamp()),
        "open": float(bar["o"]), "high": float(bar["h"]),
        "low": float(bar["l"]), "close": float(bar["c"]), "volume": int(bar["v"]),
    }


class Market:
    def __init__(self, settings: Settings, store: Store, client: httpx.AsyncClient):
        self.settings, self.store, self.client = settings, store, client
        self.catalog_stale = False
        self.catalog_error: str | None = None
        self._catalog: dict[str, dict] = {}
        self._catalog_at = 0.0
        self._catalog_retry_at = 0.0
        self._catalog_lock = asyncio.Lock()
        self._data_lock = asyncio.Lock()
        self._rate_lock = asyncio.Lock()
        self._calls: deque[float] = deque()

    async def _get(self, path: str, params: dict | None = None, trading: bool = False):
        if not self.settings.configured:
            raise MarketError("Add your Alpaca API key and secret to the local .env file, then restart.", 503)
        base = self.settings.alpaca_trading_base_url if trading else "https://data.alpaca.markets"
        for attempt in range(3):
            # Leave headroom below Basic's 200 requests/minute, including retries.
            async with self._rate_lock:
                now = time.monotonic()
                while self._calls and now - self._calls[0] >= 60:
                    self._calls.popleft()
                if len(self._calls) >= 150:
                    raise MarketError("Local request limit reached. Please wait a minute and retry.", 429)
                self._calls.append(now)
            try:
                response = await self.client.get(base + path, params=params, headers=self.settings.headers)
            except httpx.RequestError:
                if attempt == 2:
                    raise MarketError("Cannot reach Alpaca. Check your internet connection and retry.") from None
                await asyncio.sleep(0.5 * 2**attempt)
                continue
            if response.status_code in (401, 403):
                raise MarketError("Alpaca rejected the credentials or feed permission. Check your .env and account.", 503)
            if response.status_code == 429:
                raise MarketError("Alpaca's rate limit was reached. Please wait a minute and retry.", 429)
            if response.status_code >= 500 and attempt < 2:
                await asyncio.sleep(0.5 * 2**attempt)
                continue
            if response.is_error:
                raise MarketError(f"Alpaca could not fulfill this data request (HTTP {response.status_code}).")
            try:
                return response.json()
            except ValueError:
                raise MarketError("Alpaca returned an unexpected response. Please retry.") from None

    async def catalog(self) -> dict[str, dict]:
        if self._catalog and time.monotonic() - self._catalog_at < 3600:
            return self._catalog
        async with self._catalog_lock:
            if self._catalog and time.monotonic() - self._catalog_at < 3600:
                return self._catalog
            cached = self.store.get("nasdaq-assets", 86400)
            if cached:
                self._catalog = {item["symbol"]: item for item in cached}
                self._catalog_at = time.monotonic()
                return self._catalog
            if time.monotonic() < self._catalog_retry_at:
                if self._catalog:
                    return self._catalog
                raise MarketError(self.catalog_error or "Nasdaq directory is temporarily unavailable.", 503)
            try:
                assets = await self._get("/v2/assets", {"status": "active", "asset_class": "us_equity"}, trading=True)
                filtered = [
                    {"symbol": a["symbol"], "name": a["name"], "exchange": "NASDAQ"}
                    for a in assets
                    if a.get("exchange") == "NASDAQ" and a.get("status") == "active"
                    and a.get("class") == "us_equity"
                    and re.fullmatch(r"[A-Z][A-Z0-9.\-]{0,14}", a.get("symbol", ""))
                ]
                if not filtered:
                    raise MarketError("Alpaca returned an empty Nasdaq directory. Please retry.")
                self.store.put("nasdaq-assets", filtered)
                self._catalog = {item["symbol"]: item for item in filtered}
                self._catalog_at = time.monotonic()
                self.catalog_stale, self.catalog_error = False, None
            except MarketError as exc:
                self.catalog_error = exc.message
                self._catalog_retry_at = time.monotonic() + 30
                old = self.store.get("nasdaq-assets")
                if not old:
                    raise
                self._catalog = {item["symbol"]: item for item in old}
                self.catalog_stale = True
            return self._catalog

    async def asset(self, value: str) -> dict:
        symbol = symbol_key(value)
        catalog = await self.catalog()
        if symbol not in catalog:
            raise MarketError("This symbol is not an active Nasdaq listing in Alpaca's directory.", 404)
        return catalog[symbol]

    async def snapshots(self, symbols: list[str]) -> dict:
        if not symbols:
            return {"snapshots": {}, "feed": "iex", "fetched_at": datetime.now(UTC).isoformat()}
        symbols = sorted(set(symbol_key(s) for s in symbols))
        if len(symbols) > 30:
            raise MarketError("Request at most 30 symbols at once.", 422)
        for symbol in symbols:
            await self.asset(symbol)
        key = "snapshots:" + ",".join(symbols)
        async with self._data_lock:
            if cached := self.store.get(key, 15):
                return cached
            raw = await self._get("/v2/stocks/snapshots", {"symbols": ",".join(symbols), "feed": "iex"})
            data = {}
            for symbol in symbols:
                item = raw.get(symbol) or {}
                trade, quote = item.get("latestTrade") or {}, item.get("latestQuote") or {}
                daily, previous = item.get("dailyBar") or {}, item.get("prevDailyBar") or {}
                minute = item.get("minuteBar") or {}
                # No price is invented when IEX has no observations for a symbol.
                price = trade.get("p") or minute.get("c") or daily.get("c")
                stamp = trade.get("t") if trade.get("p") else (minute.get("t") if minute.get("c") else daily.get("t"))
                prev = previous.get("c")
                change = price - prev if price is not None and prev else None
                data[symbol] = {
                    "symbol": symbol, "price": price, "timestamp": stamp,
                    "change": change, "change_percent": change / prev * 100 if change is not None else None,
                    "previous_close": prev, "open": daily.get("o"), "high": daily.get("h"),
                    "low": daily.get("l"), "volume": daily.get("v"), "session_date": daily.get("t"),
                    "bid": quote.get("bp") or None, "ask": quote.get("ap") or None,
                    "quote_timestamp": quote.get("t"),
                }
            result = {"snapshots": data, "feed": "iex", "fetched_at": datetime.now(UTC).isoformat()}
            self.store.put(key, result)
            return result

    async def clock(self) -> dict:
        async with self._data_lock:
            if cached := self.store.get("clock", 30):
                return cached
            raw = await self._get("/v2/clock", trading=True)
            result = {k: raw[k] for k in ("timestamp", "is_open", "next_open", "next_close")}
            self.store.put("clock", result)
            return result

    async def bars(self, symbol: str, period: str) -> dict:
        asset = await self.asset(symbol)
        symbol = asset["symbol"]
        if period not in RANGES:
            raise MarketError("Choose one of: " + ", ".join(RANGES), 422)
        key = f"bars:{symbol}:{period}"
        async with self._data_lock:
            if cached := self.store.get(key, 45):
                return cached
            timeframe, lookback, visible_days = RANGES[period]
            now = datetime.now(UTC)
            params = {
                "timeframe": timeframe, "start": (now - timedelta(days=lookback)).date().isoformat(),
                "end": now.isoformat(), "feed": "iex", "adjustment": "split",
                "limit": 10000, "sort": "asc",
            }
            raw_bars = []
            for _ in range(20):
                raw = await self._get(f"/v2/stocks/{symbol}/bars", params)
                raw_bars.extend(raw.get("bars") or [])
                token = raw.get("next_page_token")
                if not token:
                    break
                params["page_token"] = token
            else:
                raise MarketError("History exceeded the demo's page limit. Select a shorter range.")
            unique = {bar["t"]: normalize_bar(bar) for bar in raw_bars}
            bars = sorted(unique.values(), key=lambda b: b["time"])
            if timeframe != "1Day":
                bars = [b for b in bars if 570 <= (
                    (dt := datetime.fromtimestamp(b["time"], NY)).hour * 60 + dt.minute
                ) < 960]
            enriched = with_indicators(bars)
            if period == "1D" and enriched:
                latest = datetime.fromtimestamp(enriched[-1]["time"], NY).date()
                enriched = [b for b in enriched if datetime.fromtimestamp(b["time"], NY).date() == latest]
            elif visible_days:
                cutoff = int((now - timedelta(days=visible_days)).timestamp())
                enriched = [b for b in enriched if b["time"] >= cutoff]
            result = {
                "symbol": symbol, "asset": asset, "range": period, "timeframe": timeframe,
                "feed": "iex", "adjustment": "split", "session": "regular",
                "bars": enriched, "fetched_at": now.isoformat(),
                "empty_reason": None if enriched else "No IEX bars available for this listing and period.",
            }
            self.store.put(key, result)
            return result
