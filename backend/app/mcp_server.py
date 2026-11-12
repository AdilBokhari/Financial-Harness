from typing import Annotated, Any, Literal

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from .market import MarketError

TOOL_NAMES = {"search_nasdaq", "stock_quote", "technical_analysis", "company_financials", "compare_stocks", "start_analysis", "analysis_result"}


def make_mcp(research_getter, jobs_getter=None, owner_getter=None):
    server = MCPServer("Meridian Research", version="0.2.0", instructions=
        "Read-only Nasdaq research tools. All prices are IEX. Preserve source dates, fiscal periods and missing-data warnings.")
    annotations = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=True)

    async def run(method, *args):
        try:
            return await getattr(research_getter(), method)(*args)
        except MarketError as exc:
            raise ToolError(exc.message) from None

    @server.tool(annotations=annotations)
    async def search_nasdaq(query: Annotated[str, Field(max_length=100)]) -> dict[str, Any]:
        """Find active Nasdaq symbols by company name or ticker. Use before guessing an unfamiliar symbol."""
        return await run("search", query)

    @server.tool(annotations=annotations)
    async def stock_quote(symbol: Annotated[str, Field(min_length=1, max_length=15)]) -> dict[str, Any]:
        """Fetch an observed IEX snapshot including source timestamps, bid/ask and prior-close change."""
        return await run("quote", symbol)

    @server.tool(annotations=annotations)
    async def technical_analysis(symbol: Annotated[str, Field(min_length=1, max_length=15)],
                                 period: Literal["1D", "1W", "1M", "3M", "6M", "1Y"] = "1M") -> dict[str, Any]:
        """Calculate price momentum, moving averages, RSI and MACD from observed IEX bars; include a chart."""
        return await run("technical", symbol, period)

    @server.tool(annotations=annotations)
    async def company_financials(symbol: Annotated[str, Field(min_length=1, max_length=15)]) -> dict[str, Any]:
        """Get sourced SEC annual statements, directly reported quarterly earnings, filings and annual-basis valuation."""
        return await run("financials", symbol)

    @server.tool(annotations=annotations)
    async def compare_stocks(symbols: Annotated[list[str], Field(min_length=2, max_length=3)],
                              period: Literal["1M", "3M", "1Y"] = "3M") -> dict[str, Any]:
        """Compare two/three Nasdaq companies: fiscal growth, margins, valuation and aligned IEX price returns. Includes chart/table."""
        return await run("compare", symbols, period)

    @server.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=True))
    async def start_analysis(
        symbols: Annotated[list[str], Field(min_length=1, max_length=3)],
        kind: Literal["projection", "risk", "scenario", "python"] = "risk",
        horizon: Annotated[int, Field(ge=5, le=252)] = 63,
        investment: Annotated[float, Field(gt=0, le=100000000)] = 10000,
        annual_return: Annotated[float, Field(ge=-90, le=100)] = 8,
        shock_percent: Annotated[float, Field(ge=-90, le=200)] = -10,
        code: Annotated[str, Field(max_length=16000)] = "",
    ) -> dict[str, Any]:
        """Queue a saved background Python analysis. Use ONLY when the user requests a projection/bootstrap, risk calculation, what-if scenario, or custom Python calculation. No trading. Presets need no code. For kind=python write Python that reads /home/user/data.json (symbols, prices: rows with date and symbol close columns) and writes /home/user/result.json. Result schema: {summary:str, metrics:[{label:str,value:finite number,unit:str}], rows:[flat dicts], series:[{label:str,points:[{date:YYYY-MM-DD,value:finite number}]}], assumptions:[str], warnings:[str]}. Max 6 series, 1000 ordered unique dated points/rows, 16 metrics. Only Python stdlib/numpy/pandas available; no internet, credentials, local app files or package installs. Return job ID, never claim queued calculations are finished. Jobs can be opened in Analysis lab."""
        from .jobs import AnalysisInput
        from .research import envelope
        if jobs_getter is None:
            raise ToolError("Background analysis is unavailable in this session.")
        owner = owner_getter() if owner_getter else None
        if owner_getter and owner is None:
            raise ToolError("Please log in to run an analysis.")
        try:
            body = AnalysisInput(symbols=symbols, kind=kind, horizon=horizon, investment=investment,
                                 annual_return=annual_return, shock_percent=shock_percent, code=code)
            job = await jobs_getter().submit(body, user_id=owner) if owner_getter else await jobs_getter().submit(body)
        except (MarketError, ValueError) as exc:
            raise ToolError(exc.message if isinstance(exc, MarketError) else "Invalid analysis parameters.") from None
        return envelope("job", job["title"], {"id": job["id"], "status": job["status"], "kind": kind},
                        assumptions=["Execution happens in an isolated E2B sandbox via the local Celery worker."],
                        warnings=["This job is queued, not a completed forecast. Open Analysis lab to see progress and saved results."])

    @server.tool(annotations=annotations)
    async def analysis_result(job_id: Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]) -> dict[str, Any]:
        """Read a saved background job by its exact ID. Do not poll repeatedly within one turn. Completed data includes summary, metrics, assumptions and provenance."""
        from .research import envelope
        owner = owner_getter() if owner_getter else None
        if owner_getter and owner is None:
            raise ToolError("Please log in to read an analysis.")
        job = jobs_getter().jobs.get(job_id, user_id=owner) if jobs_getter and owner_getter else (
            jobs_getter().jobs.get(job_id) if jobs_getter else None)
        if job is None:
            raise ToolError("Analysis not found.")
        result = job.get("result") or {}
        return envelope("job", job["title"], {"id": job_id, "status": job["status"], "error": job["error"],
                        "summary": result.get("summary"), "metrics": result.get("metrics", []),
                        "rows": result.get("rows", [])[:20]}, sources=job["sources"],
                        assumptions=result.get("assumptions", []), warnings=result.get("warnings", []) +
                        ([] if job["status"] == "complete" else ["Results are not complete; open Analysis lab for status."]))

    return server
