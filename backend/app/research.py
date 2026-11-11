"""Deterministic, read-only research operations shared by REST and MCP."""

from datetime import UTC, datetime

from .market import Market, MarketError
from .sec import SEC, source

IEX_NOTE = "Nasdaq is the listing exchange. Prices/volume are IEX observations, not consolidated market coverage."
FISCAL_NOTE = "Annual periods follow each issuer's fiscal calendar. Comparisons can have different fiscal year ends."


def envelope(kind: str, title: str, data: dict, sources=None, assumptions=None, warnings=None):
    return {"kind": kind, "title": title, "data": data, "sources": sources or [],
            "assumptions": assumptions or [], "warnings": warnings or []}


def fact_value(row: dict | None, metric: str):
    fact = row["values"].get(metric) if row else None
    return fact.get("value") if isinstance(fact, dict) else fact


class Research:
    def __init__(self, market: Market, sec: SEC):
        self.market, self.sec = market, sec

    async def search(self, query: str):
        if len(query) > 100:
            raise MarketError("Search is limited to 100 characters.", 422)
        query = query.strip().upper()
        catalog = await self.market.catalog()
        matches = [a for a in catalog.values() if query in a["symbol"] or query in a["name"].upper()]
        matches.sort(key=lambda a: (a["symbol"] != query, not a["symbol"].startswith(query), a["symbol"]))
        now = datetime.now(UTC).isoformat()
        return envelope("search", "Nasdaq directory", {"assets": matches[:12]},
            [source("https://docs.alpaca.markets/us/docs/assets", "Alpaca active Nasdaq directory", "Alpaca", now, now)],
            warnings=["Cached Nasdaq directory; refresh failed."] if self.market.catalog_stale else [])

    async def quote(self, symbol: str):
        symbol = (await self.market.asset(symbol))["symbol"]
        raw = await self.market.snapshots([symbol])
        snap = raw["snapshots"][symbol]
        return envelope("quote", f"{symbol} · IEX snapshot", snap,
            [source(f"https://data.alpaca.markets/v2/stocks/{symbol}/snapshot?feed=iex", f"{symbol} IEX snapshot", "Alpaca IEX", snap["timestamp"], raw["fetched_at"])],
            [IEX_NOTE, "Change is relative to the previous IEX daily close, not the selected chart period."],
            [] if snap["price"] is not None else ["No IEX price observation is available."])

    async def technical(self, symbol: str, period: str = "1M"):
        history = await self.market.bars(symbol, period)
        bars = history["bars"]
        first, last = (bars[0], bars[-1]) if bars else (None, None)
        data = {"symbol": history["symbol"], "range": period, "history": history,
            "summary": {"start": first["time"] if first else None, "end": last["time"] if last else None,
                "price_return_percent": (last["close"] / first["close"] - 1) * 100 if first and first["close"] else None,
                "rsi14": last["rsi"] if last else None, "sma20": last["sma20"] if last else None,
                "sma50": last["sma50"] if last else None, "macd_histogram": last["histogram"] if last else None,
                "last_close": last["close"] if last else None,
                "volume": sum(b["volume"] for b in bars), "bars": len(bars)}}
        return envelope("technical", f"{history['symbol']} · {period} technical analysis", data,
            [source(f"https://data.alpaca.markets/v2/stocks/{history['symbol']}/bars?feed=iex&timeframe={history['timeframe']}",
                    f"{history['symbol']} {history['timeframe']} IEX bars", "Alpaca IEX",
                    datetime.fromtimestamp(last["time"], UTC).isoformat() if last else None, history["fetched_at"])],
            [IEX_NOTE, "Split-adjusted price return uses first/last observed closes; it excludes dividends.",
             "SMA/EMA/RSI/MACD use observed bars and historical warm-up. No missing intervals are invented."],
            [] if bars else [history["empty_reason"]])

    async def financials(self, symbol: str):
        symbol = (await self.market.asset(symbol))["symbol"]
        data = await self.sec.financials(symbol)
        sources, warnings = list(data["sources"]), list(data["warnings"])
        valuation = {"price": None, "price_at": None, "annual_pe": None, "estimated_market_cap": None,
                     "price_to_annual_sales": None, "fiscal_end": None, "shares_as_of": None}
        if data["available"]:
            try:
                quote = await self.quote(symbol)
                snap = quote["data"]
                sources.extend(quote["sources"])
                latest = data["annual"][0]
                price, eps = snap["price"], fact_value(latest, "diluted_eps")
                revenue = fact_value(latest, "revenue")
                shares = data.get("latest_shares")
                cap = price * shares["value"] if price and shares and shares["value"] > 0 else None
                valuation = {"price": price, "price_at": snap["timestamp"], "fiscal_end": latest["end"],
                    "annual_pe": price / eps if price and eps and eps > 0 else None,
                    "estimated_market_cap": cap, "price_to_annual_sales": cap / revenue if cap and revenue and revenue > 0 else None,
                    "shares_as_of": shares["end"] if shares else None}
                warnings.extend(quote["warnings"])
            except MarketError as exc:
                warnings.append("Valuation unavailable: " + exc.message)
        data["valuation"] = valuation
        return envelope("financials", f"{symbol} · Company research", data, sources,
            [FISCAL_NOTE, "Standard US-GAAP facts only; unsupported tags/units remain missing. Latest filed comparatives may restate older periods.",
             "P/E uses the latest full fiscal year's reported diluted EPS, not TTM or forward EPS; nonpositive EPS yields no P/E.",
             "Market cap is an estimate: IEX price × reported company-wide shares, dated as shown. Share-class changes/splits after the filing can affect valuation.",
             "Free cash flow = operating cash flow − reported property/plant/equipment purchases; net margin = net income ÷ revenue.",
             "Quarterly rows contain directly reported ~3-month facts only. Q4, YTD and custom-taxonomy gaps are not estimated."], warnings)

    async def compare(self, symbols: list[str], period: str = "3M"):
        if not 2 <= len(symbols) <= 3 or len(set(s.upper() for s in symbols)) != len(symbols):
            raise MarketError("Compare two or three distinct Nasdaq symbols.", 422)
        if period not in ("1M", "3M", "1Y"):
            raise MarketError("Comparison period must be 1M, 3M or 1Y.", 422)
        symbols = [(await self.market.asset(s))["symbol"] for s in symbols]
        rows, histories, sources, warnings = [], {}, [], []
        for symbol in symbols:
            row = {"symbol": symbol, "name": (await self.market.asset(symbol))["name"]}
            try:
                technical = await self.technical(symbol, period)
                histories[symbol] = {b["time"]: b["close"] for b in technical["data"]["history"]["bars"]}
                row.update(technical["data"]["summary"])
                sources.extend(technical["sources"])
                warnings.extend(f"{symbol}: {w}" for w in technical["warnings"])
            except MarketError as exc:
                warnings.append(f"{symbol} price history: {exc.message}")
            try:
                fundamentals = await self.financials(symbol)
                fiscal = fundamentals["data"].get("annual", [])
                latest = fiscal[0] if fiscal else None
                row.update({"fiscal_end": latest["end"] if latest else None,
                    **{m: fact_value(latest, m) for m in ("revenue", "net_income", "revenue_growth_percent", "net_margin_percent", "diluted_eps")},
                    **fundamentals["data"].get("valuation", {})})
                sources.extend(fundamentals["sources"])
                warnings.extend(f"{symbol}: {w}" for w in fundamentals["warnings"])
            except MarketError as exc:
                warnings.append(f"{symbol} fundamentals: {exc.message}")
            rows.append(row)
        common = sorted(set.intersection(*(set(h) for h in histories.values()))) if len(histories) == len(symbols) else []
        series = []
        if len(common) > 1:
            for symbol in symbols:
                first = histories[symbol][common[0]]
                if first <= 0:
                    continue
                points = [{"time": t, "value": (histories[symbol][t] / first - 1) * 100} for t in common]
                series.append({"symbol": symbol, "points": points})
                next(r for r in rows if r["symbol"] == symbol)["aligned_return_percent"] = points[-1]["value"]
        else:
            warnings.append("Insufficient common observation dates for an aligned price comparison.")
        sources = list({s["id"]: s for s in sources}.values())
        return envelope("comparison", " vs ".join(symbols), {"symbols": symbols, "period": period, "rows": rows,
            "series": series, "aligned_start": common[0] if common else None, "aligned_end": common[-1] if common else None},
            sources, [IEX_NOTE, FISCAL_NOTE,
                "The comparison chart rebases each split-adjusted series to 0% on the first common observed date; dividends are excluded.",
                "Annual P/E and price/sales use the latest reported full fiscal year, not TTM/consensus. Missing financials are left blank."],
            list(dict.fromkeys(warnings)))


def model_view(result: dict) -> dict:
    """Don't spend model context on hundreds of chart points or years of repeated facts."""
    data = dict(result["data"])
    if result["kind"] == "technical":
        data.pop("history", None)
    elif result["kind"] == "financials":
        data["annual"] = data.get("annual", [])[:2]
        data["quarterly"] = data.get("quarterly", [])[:2]
        data.pop("sources", None)
    elif result["kind"] == "comparison":
        data.pop("series", None)
    return {**result, "data": data}
