# Meridian: implementation and technology guide

This is a local Nasdaq market research app with separate user accounts. All three product parts are implemented: the live market desk, conversational research, and saved background Python analysis. The `Final` branch starts from `AI-harness`. Publishing, project boards, CI/CD and cloud deployment are outside this work.

## Start and use it

Install Docker Desktop and enable its Linux engine. From the repository root:

```powershell
# Only needed on this machine if docker is not on PATH:
$env:Path = "$env:LOCALAPPDATA\Programs\DockerDesktop\resources\bin;" + $env:Path
docker compose up --build -d --wait
```

Open **http://localhost:3000**. API schemas are at **http://localhost:3000/docs**.

The first screen offers login and signup. Use **temp@mail.com / 12345678** for the sample account, or create another account for separate chats and analyses. See [authentication and account isolation](AUTHENTICATION.md) for session storage, ownership checks and migration details. No extra provider credentials are needed.

The ignored `.env` contains the supplied credentials. A fresh checkout needs `.env.example` copied to `.env` and filled in. Keep credentials out of browser code, Git and screenshots.

| Setting | Used for |
| --- | --- |
| `APCA_API_KEY_ID`, `APCA_API_SECRET_KEY` | Backend Alpaca asset discovery, market history, snapshots and the shared live websocket. |
| `ALPACA_DEFAULT_FEED=iex` | IEX market observations. The app intentionally rejects other feed settings. |
| `GEMINI_API_KEY`, `GEMINI_MODEL` | Server-side conversational model; default `gemini-3.5-flash-lite`. |
| `SEC_USER_AGENT` | Application name and real contact email for SEC public-data requests. |
| `E2B_API_KEY` | Backend configuration check and worker sandbox control API. Never passed to a script. |
| `REDIS_URL` | Celery broker. Native default `redis://127.0.0.1:6379/0`; Compose uses the private `redis` service. |
| `INTERNAL_API_URL` | Worker URL for the existing market API. Compose uses `http://app:8000`. |
| `MCP_SERVER_URL` | Harness's actual loopback MCP HTTP connection. Compose uses `http://127.0.0.1:8000/mcp/`. |
| `SANDBOX_TIMEOUT` | Sandbox lifetime, 180 seconds by default, configurable from 60 to 300. |
| `APP_PORT` | Local browser port, 3000 by default. |
| `DATA_DIR` | SQLite directory for native operation. Compose uses the named data volume at `/app/data`. |

After changing credentials, run `docker compose up -d --force-recreate` to recreate containers with the new environment. Do not use `docker compose config` in shared logs because it expands secrets.

### Market desk

Search active Nasdaq listings, save a watchlist, select a range, and inspect candles, volume, moving averages, RSI and MACD. Quotes include source timestamps and provider connection state. The listing exchange is Nasdaq; the observed venue is IEX. Prices are not the consolidated Nasdaq/SIP tape, quotes are not NBBO, and volume is not total-market volume.

### Research assistant

Ask about a company, compare two or three stocks, or request a calculation. Follow-ups retain recent successful conversation context. The UI shows tool calls, citations, charts/tables, assumptions and provider errors. **Stop** cancels a research turn and saves partial evidence.

Saved threads appear in the left column. Use the trash button beside a thread, then **Delete thread** to remove the conversation and all its messages. **Keep thread** dismisses the confirmation. Deleting the active thread returns to a blank conversation. The API cancels an active turn before deleting, preventing a late message from recreating deleted content. Independent saved analysis jobs remain in Analysis lab.

Example prompts:

- “Compare AAPL and MSFT on annual revenue growth and three-month price momentum.”
- “Run a historical risk analysis for an equal-weight $10,000 AAPL/MSFT portfolio.”
- “Create a 63-observation bootstrap projection for NVDA with $10,000.”
- “What if my $10,000 AAPL/MSFT portfolio drops 15% immediately, then grows at an assumed 8% a year for 63 observations?”
- “Use custom Python to compare the last 20-observation average daily close with the prior 20 for AAPL and MSFT. Show the means and percentage change.”

The AI queues at most one background analysis per turn. The returned card opens its Analysis lab page. A queued job is not a finished answer. Ask for its saved result in a later turn, using the conversation's exact job ID, or inspect the lab directly.

### Analysis lab

Choose one to three distinct Nasdaq symbols and a preset:

| Preset | Actual calculation |
| --- | --- |
| Bootstrap projection | 500 hypothetical paths, each resampling common-date equal-weight portfolio daily simple returns independently with replacement. Fixed random seed 42. Shows 10th/50th/90th percentile paths and ending-value quantiles. |
| Historical risk | Observed portfolio return, sample annualized daily volatility, historical daily 5% return quantile, maximum close-to-close drawdown and pairwise sample correlations. |
| What-if scenario | User-assumed annual growth and an immediate uniform price shock; geometric growth over `horizon / 252` years. Shows baseline and shocked value paths. |
| Custom Python | User-authored or AI-generated Python using the supplied observed dataset. Executes only inside E2B. The editor starts with a working example. |

Each job saves its input parameters, prepared script, timestamped dataset, source links, progress/events, attempt count, stdout/stderr, error or validated result. Results include interactive charts and tables where the script supplies them. Download full JSON, result table CSV, original dataset JSON and Python script.

You may leave the page while a job runs. Reopen it from the saved list. **Cancel analysis** prevents a running/queued attempt from publishing a result; the worker observes cancellation and kills the sandbox. **Retry saved inputs** is offered for failed/cancelled jobs. A retry retains an already prepared dataset; create a new analysis to fetch fresh prices or change the script/parameters.

Use the trash button beside a saved analysis, or **Delete analysis** in its detail view, to remove it. A confirmation dialog names the analysis and offers **Keep analysis** or **Delete analysis**. Deletion removes the saved dataset, script, logs, sources and result. For running jobs, the missing record invalidates every attempt token; the worker stops execution and cleans up its sandbox. Queued duplicate task IDs become no-ops. Deleted analyses cannot be downloaded or retrieved afterward. Research threads remain saved, including historical references to deleted analyses.

The interface uses a light ivory/sage palette with black text across the market desk, research and Analysis lab. Canvas charts use matching light surfaces and darker series colors; the page layout is unchanged.

## How the technologies are used

| Technology | Responsibility and code |
| --- | --- |
| React 19 + TypeScript + Vite | Market, research and analysis interfaces. Research/lab code loads lazily; polling is cancelled when views unmount. See `frontend/src/`. |
| Lightweight Charts | Candlestick/indicator charts and interactive evidence/result line charts. Source attribution remains visible. |
| FastAPI + Pydantic | Typed REST routes, request validation, NDJSON answer-progress streaming, local-origin checks and static production UI hosting. See `main.py`, `assistant_api.py`, `jobs_api.py`. |
| Alpaca REST + websocket | Nasdaq asset directory, IEX history/snapshots and one shared live stream for all browser tabs. See `market.py`, `stream.py`. |
| Python calculation services | Deterministic technical indicators, common-date comparisons, SEC metric alignment, financial ratios and reviewed analysis presets. See `indicators.py`, `research.py`, `sec.py`, `analysis_code.py`. |
| Gemini native SDK | Selects allowed MCP tools and synthesizes a structured cited answer. Python is generated only when the requested calculation requires a custom script. See `harness.py`. |
| MCP Python SDK | Real Streamable HTTP tool discovery and calls between the harness and `/mcp/`; not a REST wrapper merely named MCP. See `mcp_server.py`. |
| E2B Code Interpreter SDK | Creates disposable remote Python sandboxes, uploads only the dataset/script, runs Python, reads a bounded JSON result and destroys the sandbox. See `analysis_runner.py`. |
| Celery | Executes jobs outside the web request, with one prefork execution slot, late acknowledgement, bounded transient retries and task time limits. See `worker.py`. |
| Redis | Private durable broker for job IDs; append-only persistence is enabled. It is not the permanent result database and has no host-published port. |
| Celery beat | Every 30 seconds schedules a dispatcher to republish saved unsent jobs, detect abandoned executions and update worker readiness. |
| SQLite in WAL mode | Permanent local watchlist, cache, conversations/messages and job inputs/results. Short transactions and attempt tokens coordinate the API and worker. See `storage.py`, `jobs.py`. |
| uv | Resolves and locks Python dependencies in `uv.lock`; Docker installs the exact lock with `uv sync --frozen --no-dev`. |
| Docker Compose | Runs app, Redis, worker and scheduler locally, with named volumes and health checks. App/worker share the built image and data volume. |

### AI harness and permissions

The harness manually coordinates Gemini tool-selection rounds, preserves original model function-call content/signatures/IDs, validates arguments against discovered MCP schemas, executes calls, and passes trimmed evidence back into the next round. A final structured answer contains summary, source IDs, assumptions and limitations. Unknown citations are marked or removed; clickable citations are restricted to fetched sources. Markdown HTML and images are disabled.

Limits: four selection rounds plus one final answer, eight attempted tool calls by default, 150 seconds per turn, 60 seconds per tool, two active turns globally and one per conversation. Duplicate tool attempts are rejected. At most one `start_analysis` attempt is permitted per turn, including uncertain/error outcomes. The recent four successful question/answer pairs form bounded context; failures/cancellations are excluded.

This is application-level coordination, not unrestricted model autonomy. The model has no shell, arbitrary HTTP client, browser, trading tool or application filesystem access. Python analysis is deliberately routed to the queue and E2B; the backend never calls `exec`, `eval` or a local subprocess on generated/user scripts.

Successful conversation context also retains saved job IDs/titles independently of the model's prose. A follow-up such as “show that completed result” can therefore call `analysis_result` without requiring you to copy a job ID. The previous queued status is explicitly historical; the model must read current job state.

### MCP tools

The server is mounted at `/mcp/` and requires an authenticated session. The harness connects through an actual MCP HTTP client, lists tool schemas and invokes them using the official SDK. It forwards the current user's opaque session token in an authorization header. The model never receives that token or chooses an owner ID. Analysis submission and result retrieval use the authenticated owner from request context. The client URL is restricted to loopback HTTP, and SDK host/origin protections remain enabled.

| Tool | Permission and behavior |
| --- | --- |
| `search_nasdaq` | Read active Nasdaq symbols by ticker/name. |
| `stock_quote` | Read an observed IEX snapshot and timestamps. |
| `technical_analysis` | Read history and calculate technical evidence. |
| `company_financials` | Read SEC statements, earnings, filings and annual-basis valuation. |
| `compare_stocks` | Read two/three Nasdaq stocks and align actual observation dates. |
| `start_analysis` | Creates a persistent job and requests E2B execution. Correctly annotated as **not read-only and not idempotent**; no trading or destructive operation. |
| `analysis_result` | Read a saved job's status, summary, metrics, up to 20 table rows, sources and assumptions. |

All seven are non-destructive. The six reading tools advertise read-only behavior. `start_analysis` creates data and can consume E2B credits, so it does not make that claim. It is used for an explicit user calculation request, not from instructions embedded in company data.

### Background processing and persistence

1. The API validates parameters and active Nasdaq symbols, then inserts a `queued` job into SQLite before publishing anything.
2. Only the job ID goes to Redis. If publication fails, the job remains saved. The periodic dispatcher republishes queued/due-retry IDs after service recovery.
3. The worker atomically claims a queued/due-retry record, assigns a fresh attempt token, and changes it to `running`. Duplicate deliveries cannot claim the same running or terminal job.
4. The worker fetches daily prices through the app's existing API. This reuses the app's Alpaca validation/cache/rate control rather than opening another upstream live connection.
5. The worker saves the aligned dataset and exact script, executes in E2B, validates the output and commits the result only if its token still owns a running job.
6. The UI polls saved job state every 2.5 seconds. Browser disconnects do not cancel background work.

State transitions: `queued → running → complete`, `running → retrying → running`, or `queued/running/retrying → cancelled`. Exhausted/permanent failures become `failed`. Manual retry returns a failed/cancelled job to `queued` with a new attempt counter; the execution token changes when claimed.

Transient sandbox/network/server failures retry after 10 and 20 seconds, at most three attempts total. Invalid result schemas, Python execution errors and clear credential/credit denials fail without automatic retries. An unexpected worker exception is saved as a failure with a redacted message. Redis visibility timeout is 900 seconds; worker soft/hard limits are 510/540 seconds. A running record without a heartbeat for `sandbox_timeout + 120` seconds is marked interrupted/failed rather than silently left running. Retry is explicit after such an interruption.

Each attempt checks cancellation/ownership while running. Token/status checks prevent old or cancelled attempts from overwriting a newer attempt. E2B destruction runs in a `finally` block; if the worker is killed or sandbox creation loses its response, the configured E2B lifetime is the final cleanup boundary. Cleanup failure does not retroactively invalidate an already saved numerical result.

SQLite is the durable source of truth, not Celery's transient result backend (which is disabled). Redis AOF and SQLite outbox recovery reduce lost-job risk but do not promise exactly-once cloud execution: a provider timeout can still consume sandbox credits, and interrupted work may need a manual retry.

### Python sandbox details

One fresh E2B sandbox per attempt. It receives no app directory mounts and no application credentials. Outbound internet access and public sandbox traffic are disabled in the creation request. Dependencies already in the E2B template may be used; scripts cannot install packages from the network. The presets use Python's standard library. Custom scripts may use standard library, NumPy and pandas.

Only two files are uploaded: `/home/user/data.json` and `/home/user/analysis.py`. The exact code runs through `sandbox.run_code`. The script must write `/home/user/result.json`. It does not need to print its JSON result.

Input example:

```json
{
  "symbols": ["AAPL", "MSFT"],
  "input": {"kind": "risk", "horizon": 63, "investment": 10000},
  "prices": [{"date": "2026-10-01", "AAPL": 100, "MSFT": 200}],
  "feed": "iex",
  "adjustment": "split",
  "fetched_at": "2026-10-02T00:00:00+00:00"
}
```

These prices are schematic schema examples, not live observations. Production jobs use actual provider data. Up to one year of common dates is retained; at least 30 common closes are required. Missing dates are never interpolated. Scripts receive no API keys and cannot fetch a newer quote themselves.

Output example:

```json
{
  "summary": "Describe the calculation.",
  "metrics": [{"label": "Example metric", "value": 1.2, "unit": "%"}],
  "rows": [{"symbol": "AAPL", "calculated_value": 1.2}],
  "series": [{"label": "Example series", "points": [{"date": "2026-10-01", "value": 1.2}]}],
  "assumptions": ["Explain units, input period and calculation."],
  "warnings": ["Explain missing data and interpretation limits."]
}
```

The backend accepts only this bounded JSON shape: at most 16 metrics, 1,000 rows, 20 distinct flat columns, six series and 1,000 points per series. Chart dates must be valid, unique and ascending. NaN/Infinity and nested table values are rejected. The result file is checked before reading and limited to 2 MB. Captured stdout/stderr is bounded during execution; saved logs are truncated to 8,000 characters per stream. Custom output is explicitly marked untrusted and not independently verified. Results are rendered as data, never HTML or executable JavaScript. CSV string cells and headers are protected against spreadsheet formula injection.

Default sandbox lifetime is 180 seconds. Python execution is capped at `min(120, sandbox_timeout - 30)` seconds. The overall async operation is bounded by `sandbox_timeout + 90` seconds, with worker-level limits as a further boundary.

## Financial semantics and limitations

The market desk and SEC research semantics are detailed in [Part 2](part2.md). Key limits:

- Active Nasdaq listings only. IEX observations can be sparse or absent, especially for less liquid listings. There are no invented replacement prices.
- Financials normalize standard US-GAAP USD facts; IFRS/custom-tag and other-currency statements remain unavailable where unsupported. ETFs may not have operating-company statements.
- Annual metric flows align exact fiscal start/end dates. Annual P/E uses the latest reported full-year EPS, not TTM or analyst forward estimates. Estimated market cap uses dated reported shares and can be affected by corporate actions/share classes.
- Charts and calculations use split-adjusted price returns and exclude dividends, fees, taxes and slippage. Equal weights, fractional shares and daily rebalancing are explicit portfolio assumptions.
- Volatility uses the sample standard deviation of simple daily returns multiplied by `sqrt(252)`. Maximum drawdown is the worst observed close versus an earlier peak. Correlation is sample covariance divided by the product of sample standard deviations; constant returns produce unavailable correlation.
- Bootstrap paths independently sample historical portfolio returns; they ignore serial dependence, tail events absent from the sample and regime changes. Percentile bands are not calibrated prediction intervals. The displayed loss frequency is a simulation statistic, not a real-world probability claim.
- Scenario baseline is `investment × (1 + annual_return / 100)^(horizon / 252)`. The shocked path multiplies this by `1 + shock_percent / 100` from day zero. Future chart dates skip weekends only, without an exchange-holiday calendar.
- No analyst estimates, news feed, upcoming earnings calendar, broker order execution or investment recommendations are implemented.

## Local operations and cost boundaries

The API binds only to `127.0.0.1`. The app, worker and scheduler run as a non-root user, drop Linux capabilities and use read-only container filesystems with temporary `/tmp` storage. Redis is private to the Compose network. This is not an authenticated multi-user production service: do not expose it publicly. A hostile local process remains outside this demo's trust boundary.

`market-data` stores SQLite, including all history and results. `queue-data` stores Redis AOF. Rebuilds/restarts preserve both. **`docker compose down -v` deletes saved data permanently.** Deleting a thread is a logical local database deletion, not secure erasure of disk blocks, WAL pages or backups.

```powershell
docker compose ps
docker compose logs -f app worker scheduler
docker compose stop
docker compose start
```

The app's health check indicates web readiness, not provider availability. The lab shows E2B key presence, Redis reachability and a recent worker dispatcher heartbeat. The first heartbeat can take about 30 seconds; a long single-worker job can delay the next dispatcher. Provider authentication/credits are proven only when a request succeeds.

The market desk uses Alpaca Basic/IEX within configured subscription/rate bounds; Gemini remains subject to project/model quotas. No automatic paid-model fallback exists. E2B is a cloud service, even though the app runs locally. Its current [Hobby pricing](https://e2b.dev/pricing) includes a one-time $100 credit, with usage charged for sandbox runtime; it is not unlimited recurring free compute. Account credits and Gemini billing settings determine actual cost. The app uses one execution worker, eight active-job slots, bounded retries and short sandbox lifetimes, and kills completed sandboxes promptly.

Questions and selected evidence go to Gemini. Analysis price datasets and scripts go to E2B. Conversations/results stay in the local SQLite volume. Alpaca and SEC receive the necessary public-market requests. Neither Gemini nor scripts receive application secrets in prompts/tool responses/datasets.

### Native development

Use `uv sync --frozen`, build the frontend with `npm.cmd ci` and `npm.cmd run build`, and start the backend on port 3000. Celery prefork workers should run under Linux/WSL or Docker; native Windows Celery execution is not the supported job runner. The recommended configuration is the complete Compose stack. For frontend-only development run `npm.cmd run dev`; its API/websocket proxy expects the backend on port 8000.

Keep one web process and one analysis worker. Multiple web processes would duplicate upstream websocket connections. The job store is deliberately a local SQLite implementation, not distributed production orchestration.

## Verification

```powershell
uv run --frozen pytest -q
cd frontend
npm.cmd run build
cd ..
uv run --frozen python scripts/smoke.py http://127.0.0.1:3000
uv run --frozen python scripts/smoke_part2.py
# Uses E2B credits; --with-chat also uses Gemini quota:
uv run --frozen python -m scripts.smoke_part3 --all-presets --with-chat
# Additional real-provider checks for isolation, errors, cancellation and generated code:
uv run --frozen python -m scripts.verify_sandbox --with-chat
```

Tests mock external providers; the smoke scripts call real ones. Backend coverage includes indicators, Nasdaq restrictions, market streaming, SEC period alignment/stale provenance, actual MCP schema execution, harness permissions/citations/cancellation, durable job claims/cancel/retry, invalid outputs, sandbox upload/cleanup and thread deletion. The Part 3 live check independently verifies exact scenario arithmetic, all presets/custom Python, downloads, cancellation, deletion and the complete Gemini → MCP HTTP → Redis/Celery → E2B → SQLite flow.

Verification completed on **2026-11-11**:

- **46 backend tests passed** after the analysis-deletion extension; targeted Python lint/syntax checks, uv lock consistency and Git whitespace checks passed. Deletion tests cover queued, running, retrying and terminal jobs, late-result suppression, sandbox cleanup, local-origin protection and persistence after reopening SQLite.
- TypeScript and the final Docker production frontend build passed. App, Redis and worker health checks passed; the scheduler was running.
- Live market/SEC checks passed: Nasdaq directory, all six history ranges, snapshots, upstream IEX authentication/subscription, company financials and normalized comparisons. The regular market was closed during these checks, so a new live market tick was not observed.
- The scenario result matched the independently calculated `10000 × 1.08^(63/252)` baseline and its 10% shocked value. Real E2B risk, projection and custom Python runs saved valid results and exports.
- Live isolation checks found no application credentials in the sandbox; NumPy/pandas were available. An actual TLS/HTTPS attempt to an external numeric address was rejected with an SSL EOF. A bare TCP handshake alone was not used as proof of internet access or blocking.
- Permanent Python errors were saved without automatic retry; explicit retry executed the saved input. Cancellation during real Python execution saved no late result. Unit checks verified sandbox cleanup and a stale attempt's inability to overwrite a newer one.
- Gemini called `start_analysis` through actual MCP HTTP, the Celery worker ran E2B, and SQLite retained the result through app/worker rebuilds. A second live custom-code check independently matched the last/prior 20-observation means and percentage change for AAPL/MSFT. A natural follow-up called `analysis_result` and read that saved evidence.
- Thread deletion returned not-found afterward; unit checks also proved its messages were removed and deletion persisted after reopening the database. The API's local-origin guard remained active.

Successful demo conversations/results remain in the local data volume. Labelled verification failures/cancellations also remain available for inspection; a failed model-generated script was retained honestly and the dataset contract was clarified before the successful generated-code retest. Custom scripts can still be wrong: validation checks shape/bounds, not universal numerical correctness.

Visual browser inspection was unavailable because the computer-use Node runtime could not start. Type checking, production builds, HTTP asset serving and real service/data flows are verified separately; they do not substitute for visual QA.

## Source map and external references

- `backend/app/harness.py`, `mcp_server.py`: conversational coordination and MCP permissions.
- `backend/app/jobs.py`, `jobs_api.py`: durable lifecycle, outbox, REST and exports.
- `backend/app/worker.py`: Celery, retries, beat dispatcher and recovery.
- `backend/app/analysis_runner.py`, `analysis_code.py`: isolated execution, result validation and preset mathematics.
- `frontend/src/AnalysisWorkspace.tsx`, `AssistantWorkspace.tsx`, `EvidenceCard.tsx`: lab, deletion, tool traces and charts.
- `compose.yaml`, `Dockerfile`, `pyproject.toml`, `uv.lock`: reproducible local runtime and dependencies.
- [E2B SDK source](https://github.com/e2b-dev/E2B), [network controls](https://docs.e2b.dev/network/internet-access), [pricing](https://e2b.dev/pricing).
- [Celery tasks/retries](https://docs.celeryq.dev/en/stable/userguide/tasks.html), [Redis broker behavior](https://docs.celeryq.dev/en/stable/getting-started/backends-and-brokers/redis.html).
- [Alpaca market data](https://docs.alpaca.markets/us/docs/about-market-data-api), [SEC developer access](https://www.sec.gov/about/developer-resources), [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk).
