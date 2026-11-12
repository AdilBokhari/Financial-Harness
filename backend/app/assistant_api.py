import asyncio
import contextlib
import json
import re

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from .market import MarketError

router = APIRouter(prefix="/api")


def conversation(request: Request, key: str):
    if not re.fullmatch(r"[a-f0-9]{32}", key):
        raise MarketError("Conversation not found.", 404)
    result = request.app.state.store.conversation(key, request.state.user["id"])
    if result is None:
        raise MarketError("Conversation not found.", 404)
    return result


@router.get("/assistant/status")
async def assistant_status(request: Request):
    return request.app.state.harness.status()


@router.get("/conversations")
async def conversations(request: Request):
    return {"conversations": request.app.state.store.conversations(request.state.user["id"])}


@router.post("/conversations")
async def create_conversation(request: Request):
    return request.app.state.store.new_conversation(request.state.user["id"])


@router.get("/conversations/{key}")
async def get_conversation(request: Request, key: str):
    return conversation(request, key)


@router.delete("/conversations/{key}")
async def delete_conversation(request: Request, key: str):
    conversation(request, key)
    # Finish cancellation before deleting, so a late completion cannot recreate messages.
    task = request.app.state.turn_tasks.get(key)
    if task and not task.done():
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
    if key in request.app.state.harness.active:
        raise MarketError("Research is still stopping. Retry deletion in a moment.", 409)
    request.app.state.store.delete_conversation(key)
    return {"deleted": key}


class Prompt(BaseModel):
    text: str = Field(min_length=1, max_length=3000)
    symbol: str | None = Field(default=None, max_length=15)


@router.post("/conversations/{key}/messages")
async def send(request: Request, key: str, body: Prompt):
    current = conversation(request, key)
    if len(current["messages"]) >= 100:
        raise MarketError("This conversation is full. Start a new research conversation.", 422)
    if not body.text.strip():
        raise MarketError("Enter a research question.", 422)
    if body.symbol:
        body.symbol = (await request.app.state.market.asset(body.symbol))["symbol"]
    harness = request.app.state.harness
    harness.reserve(key)
    try:
        user = request.app.state.store.save_message(key, "user", {"text": body.text.strip(), "symbol": body.symbol})
    except Exception:
        harness.active.discard(key)
        raise

    async def events():
        queue: asyncio.Queue = asyncio.Queue()

        async def emit(data):
            queue.put_nowait(data)

        task = asyncio.create_task(harness.run(key, body.text.strip(), body.symbol, emit))
        request.app.state.research_tasks.add(task)
        request.app.state.turn_tasks[key] = task
        try:
            yield json.dumps({"type": "user", "message": user}, allow_nan=False) + "\n"
            while True:
                try:
                    item = await asyncio.wait_for(queue.get(), timeout=10)
                except TimeoutError:
                    item = {"type": "heartbeat"}
                yield json.dumps(item, allow_nan=False) + "\n"
                if item["type"] == "done":
                    break
        finally:
            if not task.done():
                task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
            request.app.state.research_tasks.discard(task)
            request.app.state.turn_tasks.pop(key, None)

    return StreamingResponse(events(), media_type="application/x-ndjson",
                             headers={"X-Accel-Buffering": "no", "Cache-Control": "no-store"})


@router.post("/conversations/{key}/cancel")
async def cancel(request: Request, key: str):
    conversation(request, key)
    task = request.app.state.turn_tasks.get(key)
    if task and not task.done():
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
    return {"conversation": conversation(request, key), "running": key in request.app.state.harness.active}


@router.get("/research/{symbol}")
async def company_research(request: Request, symbol: str):
    return await request.app.state.research.financials(symbol)


class Comparison(BaseModel):
    symbols: list[str] = Field(min_length=2, max_length=3)
    period: str = "3M"


@router.post("/compare")
async def comparison(request: Request, body: Comparison):
    return await request.app.state.research.compare(body.symbols, body.period)
