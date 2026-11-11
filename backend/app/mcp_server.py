from typing import Annotated, Any, Literal

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from .market import MarketError

TOOL_NAMES = {"search_nasdaq", "stock_quote", "technical_analysis", "company_financials", "compare_stocks"}


def make_mcp(research_getter):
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

    return server
