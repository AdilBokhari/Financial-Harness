# Meridian · Nasdaq Market Desk

A local research app for **Nasdaq-listed stocks and ETFs**, using actual Alpaca IEX observations, SEC filings, Gemini and isolated E2B Python execution. All three parts are implemented: the market desk, conversational research and saved background analyses. Docker runs the local services; Gemini and E2B remain external cloud APIs. No order execution is implemented.

**Complete usage, technology explanations, MCP/sandbox details, job processing, configuration and limitations: [docs/TECHNOLOGY.md](docs/TECHNOLOGY.md).** Earlier financial-research details: [docs/part2.md](docs/part2.md).

## Run with Docker

Requirements: Docker Desktop with the Linux engine running and an internet connection.

The local `.env` retains the supplied credentials and includes background-analysis settings. For a fresh checkout, copy `.env.example` to `.env` and fill in Alpaca, Gemini, SEC contact and E2B settings. Never commit `.env`.

```powershell
docker compose up --build -d --wait
```

Open **http://localhost:3000**. Change `APP_PORT` in `.env` to use another host port.

Choose **Log in** or **Create an account** before opening the dashboard. The sample account is **temp@mail.com**, password **12345678**; **Use sample login** fills these fields. Signup signs you in immediately. Use **Log out** in the dashboard header to switch accounts.

Each account has its own research threads and Analysis lab history, with ownership enforced by the backend and MCP tools. Existing history from before accounts were added is preserved under the sample account. Accounts and sessions persist in the same local database. The market feed, market caches and watchlist remain shared. No extra authentication service or API key is required. See [account implementation](docs/AUTHENTICATION.md).

On this machine Docker Desktop is installed per user, and its CLI directory was missing from PATH. If `docker` is not recognized, add it **for the current terminal only**, then rerun the command above:

```powershell
$env:Path = "$env:LOCALAPPDATA\Programs\DockerDesktop\resources\bin;" + $env:Path
```

```powershell
docker compose logs -f app worker scheduler
docker compose stop
docker compose start
```

The named `market-data` volume preserves watchlists, conversations, cached observations and analysis results through restarts/rebuilds. `queue-data` preserves Redis's job queue. `docker compose down` preserves both; `down -v` permanently deletes saved data.

The app binds to loopback only, runs as a non-root container user, and uses a read-only container filesystem with a writable database volume. Credentials stay server-side. Redis has no published host port. Celery executes analysis jobs in disposable E2B sandboxes without app credentials or outbound internet access.

## What works

- **Accounts:** login, signup, logout, persistent browser sessions, private chats and saved analyses per user, and a ready-to-use sample account.
- **Research assistant:** saved conversations, follow-ups, sourced SEC financials/earnings/valuation, company comparisons, progress/tool traces, cancellation and thread deletion with confirmation.
- **Analysis lab:** historical risk, 500-path bootstrap projections, user-defined growth/shock scenarios and custom Python, with interactive result charts/tables, saved inputs/scripts/data, logs, downloads, progress, cancellation, retries and deletion with confirmation.
- **AI-requested calculations:** Gemini calls seven actual MCP tools, including background job submission and reading completed results. Research cards open the saved analysis directly.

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

### Install with pip instead of uv

[`requirements.txt`](requirements.txt) contains the pinned Python runtime dependencies exported from `uv.lock`, including platform markers for Windows/Linux/macOS. Use **Python 3.12 or 3.13** and **Node.js 22+**. From the repository root in PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
# Create local configuration only if it does not already exist:
if (!(Test-Path .env)) { Copy-Item .env.example .env }
# Fill in your own API keys and SEC contact in .env before starting.
cd frontend
npm.cmd ci --no-audit --no-fund
npm.cmd run build
cd ..
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 3000 --workers 1
```

On Linux/macOS, use `.venv/bin/python` instead of `.venv\Scripts\python.exe`, `npm` instead of `npm.cmd`, and copy `.env.example` to `.env` only if `.env` is absent. Open **http://localhost:3000**. Python requirements do not install the frontend's npm packages, Redis, or API credentials. Use the Docker Compose setup above for the complete app, including the background worker and scheduler; native Windows does not support the configured Celery prefork worker.

`pyproject.toml` and `uv.lock` remain the dependency source of truth. After changing dependencies, regenerate the pip file with:

```powershell
uv export --frozen --no-dev --no-emit-project --no-hashes --no-annotate --output-file requirements.txt
```

The requirements file covers running the app. Development tools such as pytest and Ruff remain in the uv development group (`uv sync --frozen`).

For frontend development, start the backend on port 8000 and run `npm.cmd run dev` from `frontend` in another terminal. Vite proxies `/api` HTTP and websocket requests to the backend. No credentials belong in `VITE_*` variables or browser code.

Use **one web process**. Multiple web processes duplicate upstream stream connections. Run the complete Compose stack for Celery/Redis; its prefork analysis worker is supported on Linux containers, not native Windows. The app is a shared single-user local workspace without authentication.

## Verification

```powershell
uv run --frozen pytest -q
cd frontend
npm.cmd run build
cd ..
# With the app already running: read-only real-provider acceptance checks
uv run --frozen python scripts/smoke.py http://127.0.0.1:3000
uv run --frozen python scripts/smoke_part2.py
# Uses E2B credits and Gemini quota:
uv run --frozen python -m scripts.smoke_part3 --all-presets --with-chat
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
  storage.py      SQLite watchlist, cache and conversations
  harness.py      Gemini orchestration and validated tool calling
  mcp_server.py   Seven actual MCP tools via Streamable HTTP
  sec.py          SEC facts/filings and reporting-period alignment
  research.py     Sourced company, technical and comparison evidence
  jobs.py         Persistent job state, attempt tokens and outbox
  jobs_api.py     Analysis API, cancellation, retries and exports
  worker.py       Celery worker, retries and periodic recovery
  analysis_runner.py  E2B sandbox execution and output validation
  analysis_code.py    Reviewed Python analysis presets
frontend/src/     React + TypeScript market/research/analysis UI
tests/           Isolated provider-mocked backend checks
scripts/         Local startup and real-provider smoke checks
Dockerfile       Node build stage + uv/Python runtime
compose.yaml     Local app, Redis, Celery worker/beat and persistent volumes
```

SQLite lives at `data/market.db` outside Docker and `/app/data/market.db` inside Docker. Host and container use separate data stores. TradingView attribution is retained for Lightweight Charts.

## Scope and cost

E2B's [Hobby plan](https://e2b.dev/pricing) offers a one-time usage credit; sandbox compute is not unlimited recurring free usage. Gemini is subject to project/model quotas and billing settings. No paid-model fallback is attempted. Analysis is hypothetical, with assumptions attached; custom Python output is explicitly marked unverified. This is a local demo, not an authenticated public service.

Jira/boards, CI/CD, deployment, presentation and architecture diagram remain outside this implementation. The `Final` work remains local and is not pushed.
