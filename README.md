# Meridian · Nasdaq Market Desk

A local research demo for **Nasdaq-listed stocks and ETFs**, using actual Alpaca IEX observations, SEC filings and Gemini. Part 1 provides the market desk; Part 2 adds the research assistant and MCP tools. No mock prices, order execution, cloud deployment or external database is involved.

**Part 2 usage, configuration, tools, financial semantics and verification: [docs/part2.md](docs/part2.md).**

## Run with Docker

Requirements: Docker Desktop with the Linux engine running and an internet connection.

The local `.env` has been created with the supplied credentials. For a fresh checkout, copy `.env.example` to `.env` and fill in the Alpaca key and secret. Never commit `.env`.

```powershell
docker compose up --build -d --wait
```

Open **http://localhost:3000**. Change `APP_PORT` in `.env` to use another host port.

On this machine Docker Desktop is installed per user, and its CLI directory was missing from PATH. If `docker` is not recognized, add it **for the current terminal only**, then rerun the command above:

```powershell
$env:Path = "$env:LOCALAPPDATA\Programs\DockerDesktop\resources\bin;" + $env:Path
```

```powershell
docker compose logs -f app
docker compose stop
docker compose start
```

The named `market-data` volume preserves watchlists and cached observations through restarts and rebuilds. `docker compose down` also preserves it; `down -v` permanently deletes this demo's saved data.

The app binds to loopback only, runs as a non-root container user, and uses a read-only container filesystem with a writable database volume. Alpaca, Gemini and SEC settings are passed to the backend; credentials never enter browser code. E2B remains unused until Part 3.

## What works

- Search the active Nasdaq directory supplied by Alpaca, by ticker or company name. Backend validation rejects other listing exchanges on search, stock, snapshot, watchlist and stream endpoints.
- Persist a shared local watchlist; add a listing with **Watch**, remove with the star or the watchlist row's × control. Browse with **Find a symbol** or **Ctrl/Cmd K**.
- View live last trades and bid/ask quotes from IEX, with source timestamps and connection state.
- Interactive candlesticks and line charts: pan, zoom, crosshair OHLC inspection and reset view.
- Six chart ranges: `1D` (latest observed regular session, 1-minute bars), `1W` (15-minute bars), `1M`, `3M`, `6M`, `1Y` (daily bars).
- IEX volume, SMA 20/50, EMA 20, Wilder RSI 14 and MACD 12/26/9. Toggle indicators above the chart. Calculations use additional historical warm-up bars before trimming the displayed range.
- A table of the latest 100 visible bars and CSV export of the full selected range, including indicators and source/adjustment metadata.
- Session OHLC, prior close, observed volume, market clock and next regular session times, displayed in New York time with DST handled.
- Empty, unavailable, stale-price, provider-error and reconnect states. Last retrieved charts remain visible with an error notice if a later refresh fails.

## Data semantics and free-tier limits

**Nasdaq is the listing exchange; IEX is the observation venue.** IEX can report trades in Nasdaq-listed securities. These are not consolidated Nasdaq/SIP prices, NBBO quotes or total-market volumes. Less liquid symbols may have sparse/no IEX observations.

- Free Alpaca Basic supports up to **30 streaming symbols** and **200 historical requests/minute**. One shared upstream connection serves all tabs. This app caps its own upstream REST traffic at 150 requests/minute and caches repeated requests.
- Up to **29 saved watchlist symbols**, leaving a slot for browsing. Additional browser tabs can use the remaining capacity; attempts to exceed 30 unique live symbols return a visible error.
- Live trades/quotes stream as received. Official minute, daily and corrected-bar events invalidate the matching history cache and refresh the selected chart and indicators. A 60-second background refresh also runs; REST history otherwise has a 45-second shared cache. Charts are not redrawn from arbitrary trade ticks because trade conditions affect official OHLC aggregation.
- Intraday charts include **09:30–16:00 New York time** only. The live price and bid/ask may reflect observations outside that window. Daily history uses Alpaca's daily aggregates.
- `1D` shows the latest session with observed regular-session bars, including on weekends or before the next session opens. Its date is visible above the chart.
- History uses `feed=iex` and `adjustment=split`. Session snapshots are the provider's observed snapshot values. Historical values and returns can change after corporate-action adjustments. Displayed change is vs the snapshot's previous IEX daily close, not return over the selected chart range.
- RSI uses Wilder smoothing; EMA is seeded with the initial simple average. MACD is EMA 12 minus EMA 26, with an EMA 9 signal. Missing warm-up values remain blank, not zero. Indicators operate on observed bars only; missing IEX intervals are not filled with invented prices or volume.
- Market-open status describes the regular US equity session, not a guarantee of an IEX trade in every symbol. A connected websocket can be idle while the market is closed.
- Cached directory data is explicitly marked if refresh fails. Failed live data requests are not silently replaced with sample prices.

Source documentation: [Alpaca plans](https://docs.alpaca.markets/us/docs/about-market-data-api), [IEX vs SIP](https://docs.alpaca.markets/us/docs/market-data-faq), [stock streams](https://docs.alpaca.markets/us/docs/real-time-stock-pricing-data).

## Run without Docker

Requirements: `uv` and Node.js 22+. Python 3.12 can be provisioned by `uv`.

From the repository root:

```powershell
$env:UV_CACHE_DIR = Join-Path $PWD '.uv-cache'
$env:UV_PYTHON_INSTALL_DIR = Join-Path $PWD '.uv-python'
uv sync --frozen
cd frontend
npm.cmd ci --no-audit --no-fund
npm.cmd run build
cd ..
uv run --frozen uvicorn backend.app.main:app --host 127.0.0.1 --port 3000 --workers 1
```

For frontend development, start the backend on port 8000 and run `npm.cmd run dev` from `frontend` in another terminal. Vite proxies `/api` HTTP and websocket requests to the backend. No credentials belong in `VITE_*` variables or browser code.

Use **one backend worker/process**. Multiple processes duplicate upstream stream connections and are intentionally outside this local demo's scope. The watchlist is shared locally, without per-user authentication.

## Verification

```powershell
uv run --frozen pytest -q
cd frontend
npm.cmd run build
cd ..
# With the app already running: read-only real-provider acceptance checks
uv run --frozen python scripts/smoke.py http://127.0.0.1:3000
```

Tests cover Nasdaq restrictions, observed/missing snapshots, indicator reference values, warm-up alignment, history pagination/cache, regular-session filtering, persisted watchlists, origin checks, websocket fanout and symbol limits. The live smoke script checks all chart ranges and upstream authentication/subscription; incoming trade events depend on market activity.

API documentation is available at **http://localhost:3000/docs**. Health (`/api/health`) checks process readiness; `/api/status` independently reports upstream feed health. An application can be healthy while a provider connection is unavailable.

## Project layout

```text
backend/app/
  config.py       Environment settings; secret fields are never returned
  main.py         FastAPI endpoints, local origin checks and static frontend
  market.py       Alpaca REST, Nasdaq validation, pagination and caching
  stream.py       One upstream websocket, subscription union and reconnection
  indicators.py   Pure Python technical calculations
  storage.py      SQLite watchlist and cache
frontend/src/     React + TypeScript dashboard and Lightweight Charts
tests/           Isolated provider-mocked backend checks
scripts/         Local startup and real-provider smoke checks
Dockerfile       Node build stage + uv/Python runtime
compose.yaml     Local app and persistent volume
```

SQLite lives at `data/market.db` outside Docker and `/app/data/market.db` inside Docker. Local host and container use separate data stores. The API keys authenticate only with Alpaca; this app never places orders. TradingView attribution is retained for Lightweight Charts.

## Deferred

Part 2's Gemini conversation, MCP research tools and SEC fundamentals are implemented; see [docs/part2.md](docs/part2.md). Python sandbox execution, Celery/Redis workers, projections and saved long-running analyses belong to Part 3. Jira/boards, CI/CD, cloud deployment, presentation and architecture diagram remain outside this implementation.
