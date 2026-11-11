"""Read-only live acceptance checks. Requires the local app to be running."""
import asyncio
import json
import sys
from html.parser import HTMLParser

import httpx
from websockets.asyncio.client import connect


async def main():
    base = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:3000"
    async with httpx.AsyncClient(base_url=base, timeout=60) as client:
        root = await client.get("/")
        root.raise_for_status()
        assert "Meridian" in root.text

        class Assets(HTMLParser):
            paths = []

            def handle_starttag(self, tag, attrs):
                for key, value in attrs:
                    if key in ("src", "href") and value and value.startswith("/assets/"):
                        self.paths.append(value)

        parser = Assets()
        parser.feed(root.text)
        assert len(parser.paths) >= 2
        for path in parser.paths:
            response = await client.get(path)
            response.raise_for_status()
        print("PASS built frontend HTML, JavaScript and CSS served")
        for path in ["/api/health", "/api/assets?q=AAPL", "/api/watchlist", "/api/clock",
                     "/api/snapshots?symbols=AAPL,MSFT,QQQ", "/api/stocks/AAPL/bars?range=1M"]:
            response = await client.get(path)
            response.raise_for_status()
            body = response.json()
            if path.endswith("range=1M"):
                assert body["bars"], "No historical bars received"
                assert body["feed"] == "iex"
                print(f"PASS history: {len(body['bars'])} bars; last close {body['bars'][-1]['close']}")
            elif path.startswith("/api/assets"):
                assert body["assets"][0]["symbol"] == "AAPL"
                assert all(a["exchange"] == "NASDAQ" for a in body["assets"])
                print(f"PASS Nasdaq directory: {body['total']} active listings")
            elif path == "/api/clock":
                print(f"PASS market clock: is_open={body['is_open']}")
            else:
                print(f"PASS {path}")
        response = await client.get("/api/stocks/IBM/bars?range=1M")
        assert response.status_code == 404, "Non-Nasdaq listing must be rejected"
        print("PASS non-Nasdaq symbol rejected")
        for period in ("1D", "1W", "3M", "6M", "1Y"):
            response = await client.get(f"/api/stocks/AAPL/bars?range={period}")
            response.raise_for_status()
            data = response.json()
            assert data["bars"], f"No bars for {period}"
            assert all(b["high"] >= b["low"] for b in data["bars"])
            print(f"PASS {period}: {len(data['bars'])} bars, {data['timeframe']}")
    url = base.replace("http://", "ws://").replace("https://", "wss://")
    async with connect(url + "/api/stream?symbol=AAPL") as socket:
        async with asyncio.timeout(40):
            while True:
                data = json.loads(await socket.recv())
                status = data.get("status", data)
                if status.get("state") == "connected":
                    print("PASS upstream IEX authenticated and subscribed")
                    break
                if status.get("state") == "error":
                    raise RuntimeError(status.get("message"))
    print("Live acceptance checks passed. Market events depend on current IEX activity.")


if __name__ == "__main__":
    asyncio.run(main())
