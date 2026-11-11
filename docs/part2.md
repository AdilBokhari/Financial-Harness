# Part 2 · AI harness and company research

This document records the original Part 2 milestone on `AI-harness`, based on `Frontend`. Part 3 is now implemented on the local `Final` branch. For the current seven-tool MCP interface, E2B execution, Celery/Redis jobs, thread deletion and complete setup, see [TECHNOLOGY.md](TECHNOLOGY.md). The sections below describe Part 2 behavior before that extension.

## Use the product

Run `docker compose up --build -d --wait`, then open http://localhost:3000. If Docker is not on PATH, use the per-user PATH command in the root README.

Choose **Research assistant** in the sidebar. The **Assistant** tab supports questions such as:

- “Compare AAPL and MSFT on annual revenue growth and 3-month price momentum.”
- “Summarize NVDA's latest reported financial performance and annual valuation.”
- “Explain AAPL's RSI, moving averages and MACD over the last month.”

Questions show which tools run, then display an answer, chart/table evidence, source links, reporting dates, assumptions and missing-data notices. Follow-up questions use the recent successful conversation context. **Stop** cancels the running turn and saves partial evidence. Leaving the research workspace disconnects the request and also saves a cancelled turn.

The **Company research** tab reads the selected dashboard symbol directly. It works without a Gemini request and includes an annual performance chart, income/balance/cash-flow tables, reported quarterly earnings and recent filing links. Select another listing from the watchlist or Nasdaq search to change the context. Part 1's market desk remains available.

## Local configuration

The ignored `.env` retains the supplied keys and includes:

```dotenv
GEMINI_API_KEY=<your key>
GEMINI_MODEL=gemini-3.5-flash-lite
SEC_USER_AGENT=MeridianLocalDemo/0.2 (contact: your-real-contact-email)
MCP_SERVER_URL=http://127.0.0.1:3000/mcp/
```

`gemini-3.5-flash-lite` was verified in the account's model listing, its documented free tier and a small generation request. Model availability and project quotas can change. The app never switches to a paid model when quota is exhausted. A billing-enabled Gemini project follows Google's billing settings; selecting a free-tier-capable model does not turn off billing on a paid project.

Compose passes Gemini and SEC settings to the backend and overrides the MCP URL to `http://127.0.0.1:8000/mcp/` **inside** the container. A native server on another port needs the corresponding loopback MCP URL. E2B remains unused and is not passed into the container.

Questions, recent conversation context and selected tool evidence are sent to Gemini. Conversation history is stored in the existing local SQLite volume. Google's free-tier data-use policy applies; this is not an offline assistant.

## Actual MCP integration

The official MCP Python SDK serves Streamable HTTP at **http://localhost:3000/mcp/**. The harness discovers schemas and executes its calls through an actual MCP HTTP client, against this endpoint. It does not substitute a REST endpoint branded as MCP.

Five tools are permitted:

| Tool | Behavior |
| --- | --- |
| `search_nasdaq` | Search active Nasdaq listings by ticker/name. |
| `stock_quote` | Read an IEX snapshot with timestamps and feed limitations. |
| `technical_analysis` | Return calculated indicators, price-return summary and observed chart bars. |
| `company_financials` | Read SEC financial facts, filing metadata and annual-basis valuation. |
| `compare_stocks` | Compare two/three distinct Nasdaq listings with aligned price series and annual metrics. |

All tool annotations are read-only and non-destructive. Tools have no order, shell, arbitrary URL, filesystem, credential or Python execution capability. The model receives tool definitions and evidence, never API keys. MCP's host/origin protection remains enabled, and the configured client URL is restricted to HTTP loopback.

Inspect from another Python process:

```python
import asyncio
from mcp import Client

async def inspect():
    async with Client("http://127.0.0.1:3000/mcp/") as client:
        print([t.name for t in (await client.list_tools()).tools])
        result = await client.call_tool("stock_quote", {"symbol": "AAPL"})
        print(result.structured_content)

asyncio.run(inspect())
```

This is an unauthenticated **single-user local demo**. Do not expose it publicly. Compose binds only to 127.0.0.1.

## Harness boundaries

- Maximum eight attempted tool calls, four tool-selection model rounds plus one structured answer request, and 150 seconds per turn by default. Each individual tool is capped at 60 seconds; provider requests also have timeouts.
- Arguments are checked against MCP JSON schemas and a fixed tool allowlist. Duplicate tool attempts within a turn are rejected. Model-supplied extra input fields are rejected.
- Two active turns globally, one per conversation. The UI supports 100 messages per conversation; start a new one when full.
- The last four successful user/assistant pairs form the bounded conversational context. Failed/cancelled turns are excluded. Numeric questions are instructed to fetch fresh evidence for the current turn.
- Original model function-call content, thought signatures and function-call IDs are preserved during tool handoffs.
- Models never supply executable UI code. Answers use escaped Markdown with raw HTML and images disabled; clickable model citations are restricted to sources actually fetched. Unrecognized citation IDs are removed or marked unavailable.
- Charts, tables, ratios and price comparisons come from deterministic Python tools, independently of the model's prose. Model prose is a synthesis and can still be mistaken; inspect the attached figures and original filings.
- Stop/disconnect/shutdown cancels active work. Partial results and status are persisted, with tool failures and quota/provider errors shown explicitly.

## Financial semantics

Financial facts use standard **US-GAAP** tags in `USD`, `USD/shares` or `shares`. IFRS/custom-taxonomy normalization, segment data and other currencies are not implemented. ETFs may have no operating-company statements; that is displayed as unavailable.

Annual rows are anchored to the revenue reporting period, or net income when revenue is absent. Flow metrics must have the **same exact start and end**; balance-sheet facts must have the same end date. Annual periods are 300–400 days, supporting 52/53-week fiscal years. The latest filed comparative wins for a period, so restated history may differ from an original filing. The metric's actual tag, form, filing date and source ID are retained.

Quarterly earnings use directly reported 75–105-day periods. YTD amounts are excluded. Missing Q4 data is not fabricated by subtracting nine-month disclosures or annual EPS. No analyst consensus, upcoming earnings calendar or news feed is provided.

Calculations:

- Annual revenue growth: latest fiscal-period revenue / preceding comparable annual revenue − 1. No growth is returned for missing/nonpositive prior revenue.
- Net margin: net income / revenue, aligned to the same annual duration.
- Free cash flow: operating cash flow − reported property/plant/equipment purchases. Missing components yield no value.
- Annual-basis P/E: observed IEX price / latest reported full-year diluted EPS. This is **not TTM/forward P/E**; nonpositive EPS yields no ratio.
- Estimated market capitalization: IEX price × latest reported company-wide common shares. The shares date is shown. Price/sales uses that estimate and the latest full fiscal-year revenue. Subsequent splits, issuance and share-class differences can affect these estimates.
- Comparison charts: intersection of observation dates across all requested symbols, rebased to 0% at the first common close. Split-adjusted price returns exclude dividends. Annual comparison columns retain each issuer's own fiscal year end.

SEC requests are serialized with at least 0.55 seconds between starts. Directory data is cached for 24 hours, company facts six hours and filing metadata one hour. If an expired cached response is used after refresh failure, sources and warnings identify it as stale and retain the original fetch date.

## Verification

```powershell
uv run --frozen pytest -q
cd frontend
npm.cmd run build
cd ..
uv run --frozen python scripts/smoke.py http://127.0.0.1:3000
uv run --frozen python scripts/smoke_part2.py --with-chat
```

The Part 2 smoke script uses real providers. `--with-chat` makes a bounded Gemini request and saves a demo conversation. Without that flag it checks MCP HTTP, SEC research and deterministic comparison only. These checks do not place orders or use E2B.

Automated checks cover period alignment, restatements, missing units, SEC stale-cache provenance, actual MCP discovery/calls, schema limits, allowlist rejection, thought-signature and call-ID preservation, bounded tool execution, cancellation persistence, conversation API/origin guards and common-date comparisons.

Verification in this implementation run: **27 backend tests passed**, the split frontend production build succeeded, the Docker container was healthy, and the real Gemini → MCP HTTP → Alpaca/SEC → sourced answer → saved conversation check passed. The successful demo comparison used three model calls and one MCP tool call. Its annual revenue growth and aligned price-return figures matched the deterministic comparison rows.

Visual browser inspection remains unverified: the available Windows Firefox computer-use path previously stopped because URL policy enforcement was unsupported. No alternative browser automation was used to bypass that restriction. Type checking, production compilation, HTTP asset serving and API/model data flow have been verified.

Part 3 remains deferred: arbitrary analysis scripts, isolated Python sandbox execution, Celery/Redis queues, projections and saved background-job management. GitHub publishing, CI/CD and deployment remain outside this task.
