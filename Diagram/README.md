# Meridian architecture diagram

- **[architecture.png](architecture.png)** — high-resolution image for a presentation or project report.
- **[architecture.svg](architecture.svg)** — editable vector diagram with selectable text; open in a browser or vector editor.
- **[generate.py](generate.py)** — reproducible diagram source.

The diagram uses AWS-inspired grouping, service blocks, colors and arrows. The symbols are generic, not official AWS service icons. It documents the actual local application; it does **not** represent an AWS deployment or claim that AWS services are configured.

## What is shown

The browser talks to the FastAPI app at `localhost:3000`. The app serves the React bundle and contains the AI harness, actual MCP HTTP server, market/SEC clients, live IEX hub and analysis API. These are components of **one app container**, not separate deployed services.

Docker Compose runs four services: app, Redis, Celery worker and Celery beat. SQLite/WAL lives in the shared `market-data` volume; Redis persists its broker data in `queue-data`. The scheduler places recovery-dispatch tasks on the broker every 30 seconds. Job IDs are published after the durable SQLite insert. The worker consumes jobs, requests observed prices from the app, executes Python in E2B, and saves validated results to SQLite. The browser retrieves progress/results through the app.

Gemini, Alpaca, SEC and E2B are external providers. E2B receives a dataset and script, without the app's credentials. Its sandbox has outbound internet disabled and is destroyed after execution or bounded by its lifetime. Gemini selects permitted tools; MCP connects those decisions to the app's research and background-analysis operations.

The only host-published port is the app's loopback binding (`127.0.0.1:3000` to container port `8000` by default). No trading path, direct browser-to-database connection or local execution of generated scripts is shown because the app implements none of those.

## Regenerate

From the repository root, with `uv` installed:

```powershell
uv run --no-project --with pillow python Diagram/generate.py
```

Pillow is used only for the PNG export; it is not added to the application's dependency lockfile. The generator uses Segoe UI on Windows, DejaVu Sans on Linux, or Pillow's fallback font. Both exports are generated from the same geometry, text and color definitions. No API keys or live provider requests are used.

Sources of truth: [`compose.yaml`](../compose.yaml), [`main.py`](../backend/app/main.py), [`harness.py`](../backend/app/harness.py), [`mcp_server.py`](../backend/app/mcp_server.py), [`jobs.py`](../backend/app/jobs.py), [`worker.py`](../backend/app/worker.py), [`analysis_runner.py`](../backend/app/analysis_runner.py) and the [technology guide](../docs/TECHNOLOGY.md).
