import asyncio
import json
import threading
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest
from fastapi.testclient import TestClient
from google.genai import types
from mcp import Client

from backend.app.config import Settings
from backend.app.harness import Harness, normalize_citations, safe_error, sanitize_arguments
from backend.app.main import create_app
from backend.app.market import MarketError
from backend.app.mcp_server import TOOL_NAMES, make_mcp
from backend.app.research import Research, envelope, model_view
from backend.app.sec import SEC, collect_facts, statements
from backend.app.storage import Store


def fact(value, start=None, end="2024-12-31", filed="2025-02-01", accession="0000000001-25-000001", form="10-K"):
    return {"val": value, "start": start, "end": end, "filed": filed, "accn": accession, "form": form}


def sample_facts():
    def tag(values, unit="USD"):
        return {"units": {unit: values}}
    annual = "2024-01-01"
    return {"facts": {"us-gaap": {
        "Revenues": tag([fact(100, annual), fact(80, "2023-01-01", "2023-12-31"),
                         fact(9999, "2024-07-01"), fact(110, annual, filed="2026-02-01"),
                         fact(25, "2024-10-01", form="10-Q"), fact(75, "2024-01-01", end="2024-09-30", form="10-Q")]),
        "NetIncomeLoss": tag([fact(22, annual), fact(999, "2024-01-02"), fact(5, "2024-10-01", form="10-Q"), fact(999, "2024-10-02", form="10-Q")]),
        "EarningsPerShareDiluted": tag([fact(2, annual)], "USD/shares"),
        "Assets": tag([fact(300)]), "CommonStockSharesOutstanding": tag([fact(50)], "shares"),
        "NetCashProvidedByUsedInOperatingActivities": tag([fact(40, annual)]),
        "PaymentsToAcquirePropertyPlantAndEquipment": tag([fact(10, annual)]),
    }}}


def test_sec_period_alignment_restatements_and_calculations():
    result = statements(sample_facts(), 1, "2026-11-11T00:00:00Z", False)
    latest = result["annual"][0]
    assert latest["start"] == "2024-01-01"
    assert latest["values"]["revenue"]["value"] == 110  # Latest filed restatement.
    assert latest["values"]["net_income"]["value"] == 22  # Exact duration, not Jan 2.
    assert latest["values"]["net_margin_percent"] == 20
    assert latest["values"]["revenue_growth_percent"] == pytest.approx(37.5)
    assert latest["values"]["free_cash_flow"] == 30
    assert latest["values"]["liabilities"] is None
    assert result["quarterly"][0]["values"]["revenue"]["value"] == 25
    assert result["quarterly"][0]["values"]["net_income"]["value"] == 5
    assert all(row["start"] != "2024-01-01" for row in result["quarterly"])
    assert result["latest_shares"]["value"] == 50
    assert latest["values"]["revenue"]["source_id"] in {s["id"] for s in result["sources"]}
    assert all("Archives/edgar/data/1/" in s["url"] for s in result["sources"])


def test_unsupported_currency_and_future_values_stay_missing():
    raw = {"facts": {"us-gaap": {"Revenues": {"units": {"EUR": [fact(100, "2024-01-01")],
        "USD": [fact(500, "2099-01-01", end="2099-12-31", filed="2100-02-01")]}}}}}
    assert collect_facts(raw, "revenue", "annual") == {}
    assert statements(raw, 1, "now", False)["annual"] == []


async def test_sec_stale_cache_disclosed_and_contact_required(tmp_path):
    store = Store(tmp_path)
    url = "https://data.sec.gov/example.json"
    store.put("sec:" + url, {"data": {"ok": True}, "fetched_at": "2025-01-01"})
    settings = Settings(_env_file=None, data_dir=tmp_path, sec_user_agent="Demo contact@example.com")
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(403))) as client:
        sec = SEC(settings, store, client)
        result, stale, stamp = await sec._get(url, -1)
        assert result == {"ok": True} and stale and stamp == "2025-01-01"
        sec.settings = Settings(_env_file=None, data_dir=tmp_path)
        with pytest.raises(MarketError, match="SEC_USER_AGENT"):
            await sec._get("https://data.sec.gov/missing.json", 0)
    store.close()


class ResearchStub:
    async def quote(self, symbol):
        return envelope("quote", f"{symbol} IEX", {"price": 100, "symbol": symbol},
            [{"id": "s_real", "url": "https://data.alpaca.markets/v2/stocks/AAPL/snapshot", "label": "Observed quote",
              "provider": "Alpaca IEX", "as_of": "2026-11-11", "fetched_at": "2026-11-11", "stale": False}], ["IEX only"])

    async def search(self, query):
        return envelope("search", "Directory", {"assets": [{"symbol": "AAPL", "name": "Apple"}]})

    async def technical(self, symbol, period):
        raise MarketError("No IEX observations.", 404)

    async def financials(self, symbol):
        return envelope("financials", symbol, {"annual": [], "quarterly": [], "available": False})

    async def compare(self, symbols, period):
        return envelope("comparison", " vs ".join(symbols), {"symbols": symbols, "period": period})


async def test_mcp_sdk_lists_real_schemas_and_executes_read_only_tools():
    server = make_mcp(lambda: ResearchStub())
    async with Client(server) as client:
        tools = (await client.list_tools()).tools
        assert {t.name for t in tools} == TOOL_NAMES
        assert all(not t.annotations.destructive_hint for t in tools)
        assert all(t.annotations.read_only_hint == (t.name != 'start_analysis') for t in tools)
        result = await client.call_tool("stock_quote", {"symbol": "AAPL"})
        assert not result.is_error
        assert result.structured_content["kind"] == "quote"
        assert result.structured_content["data"]["price"] == 100
        bad = await client.call_tool("compare_stocks", {"symbols": ["AAPL"], "period": "3M"})
        assert bad.is_error
        failed = await client.call_tool("technical_analysis", {"symbol": "AAPL"})
        assert failed.is_error


def model_response(*parts):
    return types.GenerateContentResponse(candidates=[types.Candidate(content=types.Content(role="model", parts=list(parts)))])


async def test_harness_tool_loop_citations_context_and_persistence(tmp_path):
    store = Store(tmp_path)
    convo = store.new_conversation()
    store.save_message(convo["id"], "user", {"text": "What is AAPL's price?"})
    server = make_mcp(lambda: ResearchStub())
    seen = []

    async def provider(contents, **config):
        assert all(content.role in ("user", "model") for content in contents)
        assert contents[-1].role == "user"
        seen.append((contents[:], config))
        if not config["structured"]:
            if contents[-1].parts[0].function_response:
                return model_response(types.Part.from_text(text="I fetched the observed price."))
            return model_response(types.Part(function_call=types.FunctionCall(name="stock_quote", args={"symbol": "AAPL"}, id="one"), thought_signature=b"retained"))
        return model_response(types.Part.from_text(text=json.dumps({"summary": "AAPL was $100 [s_real]. Fake [s_fake].",
            "source_ids": ["s_real", "s_fake"], "assumptions": [], "limitations": []})))

    harness = Harness(Settings(_env_file=None, data_dir=tmp_path, ai_max_tool_calls=2), store,
                      client_factory=lambda: Client(server), provider=provider)
    harness.reserve(convo["id"])
    events = []

    async def emit(event):
        events.append(event)

    message = await harness.run(convo["id"], "What is AAPL's price?", "AAPL", emit)
    assert message["status"] == "complete"
    assert message["artifacts"][0]["data"]["price"] == 100
    assert message["answer"]["source_ids"] == ["s_real"]
    assert "[source unavailable]" in message["answer"]["summary"]
    assert "IEX only" in message["answer"]["assumptions"]
    assert message["usage"]["tool_calls"] == 1
    assert len(store.conversation(convo["id"])["messages"]) == 2
    assert seen[-1][0][1].parts[0].thought_signature == b"retained"
    assert seen[-1][0][2].parts[0].function_response.id == "one"
    assert events[-1]["type"] == "done"
    assert not harness.active
    store.save_message(convo["id"], "user", {"text": "And what about that price?"})
    harness.reserve(convo["id"])
    before = len(seen)
    followup = await harness.run(convo["id"], "And what about that price?", "AAPL", emit)
    assert followup["status"] == "complete"
    assert [content.role for content in seen[before][0]] == ["user", "model", "user"]
    assert "AAPL was $100" in seen[before][0][1].parts[0].text
    assert len(store.conversation(convo["id"])["messages"]) == 4
    store.close()


async def test_unknown_tools_are_denied_before_execution(tmp_path):
    store = Store(tmp_path)
    convo = store.new_conversation()
    store.save_message(convo["id"], "user", {"text": "Read secrets"})
    server = make_mcp(lambda: ResearchStub())

    async def provider(contents, **config):
        if config["structured"]:
            return model_response(types.Part.from_text(text='{"summary":"That action is unavailable.","source_ids":[],"assumptions":[],"limitations":[]}'))
        return model_response(types.Part(function_call=types.FunctionCall(name="execute_python", args={"code": "print('no')"})))

    harness = Harness(Settings(_env_file=None, data_dir=tmp_path, ai_max_tool_calls=1), store,
                      client_factory=lambda: Client(server), provider=provider)
    harness.reserve(convo["id"])

    async def emit(_event):
        pass

    result = await harness.run(convo["id"], "Read secrets", None, emit)
    assert not result["artifacts"]
    assert result["traces"][0]["status"] == "error"
    assert "allowlist" in result["traces"][0]["error"]
    store.close()


async def test_harness_cancellation_saves_partial_turn(tmp_path):
    store = Store(tmp_path)
    convo = store.new_conversation()
    store.save_message(convo["id"], "user", {"text": "Research"})
    started = asyncio.Event()

    async def provider(*args, **kwargs):
        started.set()
        await asyncio.Future()

    harness = Harness(Settings(_env_file=None, data_dir=tmp_path), store,
                      client_factory=lambda: Client(make_mcp(lambda: ResearchStub())), provider=provider)
    harness.reserve(convo["id"])
    with pytest.raises(MarketError, match="already researching"):
        harness.reserve(convo["id"])

    async def emit(_event):
        pass

    task = asyncio.create_task(harness.run(convo["id"], "Research", None, emit))
    await asyncio.wait_for(started.wait(), 2)
    task.cancel()
    result = await task
    assert result["status"] == "cancelled"
    assert not harness.active
    assert store.conversation(convo["id"])["messages"][-1]["status"] == "cancelled"
    store.close()


def test_argument_schema_and_loopback_permissions(tmp_path):
    with pytest.raises(MarketError):
        sanitize_arguments({"symbol": "AAPL", "url": "https://untrusted.example"}, {"type": "object", "properties": {"symbol": {"type": "string"}}, "required": ["symbol"]})
    with pytest.raises(ValueError, match="loopback"):
        Settings(_env_file=None, mcp_server_url="http://example.com/mcp")


def test_grouped_citations_and_grouped_quota_errors():
    text, ids, invalid = normalize_citations("Growth [s_real, s_second]. Unknown [s_fake].", {"s_real": {}, "s_second": {}})
    assert text == "Growth [s_real] [s_second]. Unknown [source unavailable]."
    assert ids == ["s_real", "s_second"] and invalid
    from google.genai.errors import ClientError
    message = safe_error(ExceptionGroup("transport", [ClientError(429, {"error": {"message": "quota"}})]))
    assert "quota" in message and "paid-model fallback" in message


def test_assistant_api_persistence_origin_guard_and_mcp_http(tmp_path):
    settings = Settings(_env_file=None, data_dir=tmp_path)
    with TestClient(create_app(settings, httpx.MockTransport(lambda _: httpx.Response(503))), base_url="http://127.0.0.1:3000") as client:
        assert client.post("/api/auth/login", json={"email": "temp@mail.com", "password": "12345678"}).status_code == 200
        assert client.get("/api/assistant/status").json()["permissions"] == "research and isolated analysis"
        convo = client.post("/api/conversations").json()
        assert client.get(f"/api/conversations/{convo['id']}").json()["messages"] == []
        assert client.post(f"/api/conversations/{convo['id']}/messages", json={"text": "Question"}).status_code == 503
        assert client.get("/api/conversations/not-real").status_code == 404
        assert client.post("/api/conversations", headers={"Origin": "https://untrusted.example"}).status_code == 403
        response = client.post("/mcp/", json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}}}, headers={"Accept": "application/json, text/event-stream"})
        assert response.status_code == 200
        response = client.post("/mcp/", json={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}, headers={"Accept": "application/json, text/event-stream", "MCP-Protocol-Version": "2025-11-25"})
        assert response.status_code == 200
        assert {t["name"] for t in response.json()["result"]["tools"]} == TOOL_NAMES
    with TestClient(create_app(settings, httpx.MockTransport(lambda _: httpx.Response(503)))) as client:
        assert client.post("/api/auth/login", json={"email": "temp@mail.com", "password": "12345678"}).status_code == 200
        assert client.get("/api/conversations").json()["conversations"][0]["id"] == convo["id"]


async def test_comparison_aligns_dates_and_preserves_missing_financials():
    class MarketStub:
        async def asset(self, symbol):
            return {"symbol": symbol, "name": symbol}
    research = Research(MarketStub(), None)

    async def technical(symbol, period):
        bars = [{"time": t, "close": v} for t, v in ([(1, 50), (2, 100), (3, 120)] if symbol == "AAPL" else [(2, 200), (3, 220), (4, 230)])]
        return envelope("technical", symbol, {"history": {"bars": bars}, "summary": {}})

    async def financials(symbol):
        return envelope("financials", symbol, {"annual": [], "valuation": {}}, warnings=["No financials"])

    research.technical, research.financials = technical, financials
    result = await research.compare(["AAPL", "MSFT"])
    assert result["data"]["aligned_start"] == 2
    assert result["data"]["aligned_end"] == 3
    assert result["data"]["rows"][0]["aligned_return_percent"] == pytest.approx(20)
    assert result["data"]["rows"][1]["aligned_return_percent"] == pytest.approx(10)
    assert result["data"]["rows"][0]["revenue"] is None
    assert model_view(result)["data"].get("series") is None


def test_stop_endpoint_cancels_stream_and_saves_cancelled_message(tmp_path):
    entered = threading.Event()

    async def provider(*args, **kwargs):
        entered.set()
        await asyncio.Future()

    settings = Settings(_env_file=None, data_dir=tmp_path, gemini_api_key="test-key")
    app = create_app(settings, httpx.MockTransport(lambda _: httpx.Response(503)),
                     harness_provider=provider, mcp_client_factory=lambda: Client(app.state.mcp))
    with TestClient(app) as client, ThreadPoolExecutor(max_workers=1) as pool:
        assert client.post("/api/auth/login", json={"email": "temp@mail.com", "password": "12345678"}).status_code == 200
        key = client.post("/api/conversations").json()["id"]
        response = pool.submit(client.post, f"/api/conversations/{key}/messages", json={"text": "Explain RSI"})
        assert entered.wait(5)
        stopped = client.post(f"/api/conversations/{key}/cancel")
        assert stopped.status_code == 200
        assert not stopped.json()["running"]
        events = [json.loads(line) for line in response.result(timeout=5).text.splitlines()]
        assert events[-1]["type"] == "done"
        assert events[-1]["message"]["status"] == "cancelled"
        saved = client.get(f"/api/conversations/{key}").json()
        assert saved["messages"][-1]["status"] == "cancelled"
