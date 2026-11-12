"""Live acceptance checks. --with-chat makes a bounded Gemini research request."""
import argparse
import asyncio
import json

import httpx
from backend.app.harness import authenticated_mcp
from scripts.session import demo_login


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:3000")
    parser.add_argument("--with-chat", action="store_true")
    args = parser.parse_args()
    async with httpx.AsyncClient(base_url=args.url, timeout=180) as client:
        token = await demo_login(client)
        response = await client.get("/api/assistant/status")
        response.raise_for_status()
        status = response.json()
        assert status["configured"] and status["sec_configured"]
        print("PASS assistant configuration:", status["model"])
        async with authenticated_mcp(args.url + "/mcp/", token) as mcp:
            tools = (await mcp.list_tools()).tools
            assert len(tools) == 7 and all(not t.annotations.destructive_hint for t in tools)
            assert all(t.annotations.read_only_hint == (t.name != 'start_analysis') for t in tools)
            result = await mcp.call_tool("stock_quote", {"symbol": "AAPL"})
            assert not result.is_error and result.structured_content["kind"] == "quote"
            print("PASS MCP HTTP discovery and real IEX quote execution")
        response = await client.get("/api/research/AAPL")
        response.raise_for_status()
        financials = response.json()
        assert financials["data"]["available"] and financials["data"]["annual"]
        assert financials["sources"]
        print("PASS SEC financials:", financials["data"]["annual"][0]["end"], len(financials["sources"]), "sources")
        response = await client.post("/api/compare", json={"symbols": ["AAPL", "MSFT"], "period": "3M"})
        response.raise_for_status()
        comparison = response.json()
        assert len(comparison["data"]["series"]) == 2
        assert all(abs(s["points"][0]["value"]) < .000001 for s in comparison["data"]["series"])
        print("PASS comparison: two normalized series and fiscal metrics")
        if not args.with_chat:
            return
        response = await client.post("/api/conversations")
        response.raise_for_status()
        key = response.json()["id"]
        result = None
        async with client.stream("POST", f"/api/conversations/{key}/messages", json={
            "text": "Compare AAPL and MSFT on annual revenue growth and 3-month price momentum. Use the comparison tool and cite the reporting dates.", "symbol": "AAPL",
        }) as stream:
            stream.raise_for_status()
            async for line in stream.aiter_lines():
                if not line:
                    continue
                event = json.loads(line)
                if event["type"] == "tool":
                    print("TOOL", event["trace"]["name"], event["trace"]["status"])
                elif event["type"] == "done":
                    result = event["message"]
        assert result is not None, "No final message received"
        assert result["status"] == "complete", result.get("error")
        assert any(a["kind"] == "comparison" for a in result["artifacts"]), "No comparison evidence fetched"
        assert result["answer"]["summary"] and result["sources"]
        assert set(result["answer"]["source_ids"]) <= {s["id"] for s in result["sources"]}
        response = await client.get(f"/api/conversations/{key}")
        assert len(response.json()["messages"]) == 2
        print("PASS Gemini -> MCP -> providers -> sourced answer -> saved history")
        print("Model calls:", result["usage"]["model_calls"], "tool calls:", result["usage"]["tool_calls"])
        print("Conversation:", key)


if __name__ == "__main__":
    asyncio.run(main())
