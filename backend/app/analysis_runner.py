"""Fetch a bounded dataset and execute one script in a disposable E2B sandbox."""

import asyncio
import contextlib
import json
import math
from datetime import UTC, datetime

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .analysis_code import PRESET_CODE
from .jobs import AnalysisInput
from .sec import source


class AnalysisFailure(Exception):
    def __init__(self, message, transient=False):
        self.transient = transient
        super().__init__(message)


class Point(BaseModel):
    date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    value: float = Field(allow_inf_nan=False)


class Series(BaseModel):
    label: str = Field(max_length=100)
    points: list[Point] = Field(max_length=1000)


class Metric(BaseModel):
    label: str = Field(max_length=100)
    value: float | None = Field(default=None, allow_inf_nan=False)
    unit: str = Field(default="", max_length=20)


class AnalysisResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    summary: str = Field(max_length=3000)
    metrics: list[Metric] = Field(default_factory=list, max_length=16)
    rows: list[dict[str, str | float | int | bool | None]] = Field(default_factory=list, max_length=1000)
    series: list[Series] = Field(default_factory=list, max_length=6)
    assumptions: list[str] = Field(default_factory=list, max_length=30)
    warnings: list[str] = Field(default_factory=list, max_length=30)


def validate_result(text):
    if len(text.encode()) > 2_000_000:
        raise AnalysisFailure("result.json exceeds the 2 MB output limit.")
    try:
        result = AnalysisResult.model_validate_json(text)
        for series in result.series:
            dates = [datetime.strptime(p.date, "%Y-%m-%d") for p in series.points]
            if dates != sorted(set(dates)):
                raise ValueError("Chart dates must be distinct and ascending.")
        for row in result.rows:
            if len(row) > 20 or any(len(k) > 100 for k in row):
                raise ValueError("Tables are limited to 20 columns with short names.")
            for value in row.values():
                if isinstance(value, float) and not math.isfinite(value):
                    raise ValueError("Tables cannot contain NaN or Infinity.")
                if isinstance(value, str) and len(value) > 2000:
                    raise ValueError("A table cell exceeds 2,000 characters.")
        if len({key for row in result.rows for key in row}) > 20:
            raise ValueError("Tables are limited to 20 distinct columns.")
        if any(len(v) > 2000 for v in result.assumptions + result.warnings):
            raise ValueError("Assumptions and warnings must be shorter than 2,000 characters.")
        return result.model_dump()
    except (ValueError, ValidationError) as exc:
        raise AnalysisFailure("Invalid result.json. Use the documented summary/metrics/rows/series/assumptions/warnings schema; dates must be valid and ordered, and numbers finite.") from exc


async def fetch_dataset(settings, body, client=None):
    owned = client is None
    client = client or httpx.AsyncClient(timeout=45)
    histories, sources = {}, []
    try:
        for symbol in body.symbols:
            response = await client.get(f"{settings.internal_api_url.rstrip('/')}/api/stocks/{symbol}/bars", params={"range": "1Y"})
            if response.status_code != 200:
                raise AnalysisFailure("Market history is unavailable. Retry when the market data service is healthy.", response.status_code >= 500 or response.status_code == 429)
            history = response.json()
            # Exchange-local date, not a browser timezone; daily bars are midnight ET.
            from .market import NY
            histories[symbol] = {datetime.fromtimestamp(b["time"], NY).date().isoformat(): b["close"]
                                 for b in history["bars"] if b["close"] > 0 and math.isfinite(b["close"])}
            sources.append(source(
                f"https://data.alpaca.markets/v2/stocks/{symbol}/bars?feed=iex&timeframe=1Day&adjustment=split",
                f"{symbol} observed daily IEX closes", "Alpaca IEX",
                max(histories[symbol]) if histories[symbol] else None, history["fetched_at"]))
        dates = sorted(set.intersection(*(set(v) for v in histories.values())))
        if len(dates) < 30:
            raise AnalysisFailure("At least 30 common daily closes are required. Choose listings with more IEX history.")
        dataset = {"symbols": body.symbols, "input": body.model_dump(exclude={"code"}),
                   "prices": [{"date": day, **{s: histories[s][day] for s in body.symbols}} for day in dates],
                   "feed": "iex", "adjustment": "split", "fetched_at": datetime.now(UTC).isoformat()}
        return dataset, sources
    except httpx.HTTPError as exc:
        raise AnalysisFailure("Could not reach the local market data service.", True) from exc
    finally:
        if owned:
            await client.aclose()


async def read_result(files):
    info = await files.get_info("/home/user/result.json")
    if info.size > 2_000_000:
        raise AnalysisFailure("result.json exceeds the 2 MB output limit.")
    reader = await files.read("/home/user/result.json", format="stream", request_timeout=20)
    data = bytearray()
    async with reader:
        async for chunk in reader:
            if len(data) + len(chunk) > 2_000_000:
                raise AnalysisFailure("result.json exceeds the 2 MB output limit.")
            data.extend(chunk)
    try:
        return validate_result(data.decode("utf-8"))
    except UnicodeDecodeError as exc:
        raise AnalysisFailure("result.json must be UTF-8 encoded JSON.") from exc


async def execute_analysis(settings, jobs, job, token, sandbox_factory=None, data_client=None):
    body = AnalysisInput.model_validate(job["input"])
    sandbox = None

    def update(**changes):
        if not jobs.update(job["id"], token=token, allowed={"running"}, **changes):
            raise asyncio.CancelledError

    async def work():
        nonlocal sandbox
        # Retries retain the originally saved market inputs and script for reproducibility.
        dataset, sources = job.get("dataset"), job.get("sources")
        if not dataset:
            dataset, sources = await fetch_dataset(settings, body, data_client)
        code = body.code if body.kind == "python" else PRESET_CODE
        update(progress=25, stage="Creating isolated E2B sandbox", dataset=dataset, sources=sources,
               code=code, event=f"Prepared {len(dataset['prices'])} common daily observations")
        if sandbox_factory is None:
            from e2b_code_interpreter import AsyncSandbox
            factory = AsyncSandbox.create
        else:
            factory = sandbox_factory
        sandbox = await factory(api_key=settings.e2b_api_key.get_secret_value(), timeout=settings.sandbox_timeout,
                                allow_internet_access=False, network={"allow_public_traffic": False},
                                metadata={"app": "meridian", "job": job["id"]}, request_timeout=30)
        update(progress=40, stage="Uploading timestamped dataset", sandbox_id=sandbox.sandbox_id,
               event="Sandbox created: outbound internet disabled; no app credentials uploaded")
        await sandbox.files.write("/home/user/data.json", json.dumps(dataset, allow_nan=False))
        await sandbox.files.write("/home/user/analysis.py", code)
        update(progress=55, stage="Executing Python in E2B", event="Python execution started")
        output_size = 0
        def bounded_output(message):
            nonlocal output_size
            output_size += len(message.line)
            if output_size > 64000:
                raise AnalysisFailure("Python output exceeded 64,000 characters. Print less data and retry.")
        execution = await sandbox.run_code(code, timeout=min(120, settings.sandbox_timeout - 30), request_timeout=20,
                                           on_stdout=bounded_output, on_stderr=bounded_output)
        logs = {"stdout": "".join(execution.logs.stdout)[:8000], "stderr": "".join(execution.logs.stderr)[:8000]}
        update(logs=logs)
        if execution.error:
            # Sandbox output contains no application secrets, but remains plain untrusted text.
            message = f"Python {execution.error.name}: {execution.error.value}"[:1800]
            raise AnalysisFailure(message)
        update(progress=85, stage="Validating results", event="Python finished; validating result schema")
        result = await read_result(sandbox.files)
        if body.kind == "python":
            result["warnings"] += ["Custom Python output is untrusted and has not been independently verified. Inspect the saved script and dataset."]
        update(status="complete", progress=100, stage="Complete", result=result,
               event="Validated result saved locally")

    task = asyncio.create_task(work())
    try:
        async with asyncio.timeout(settings.sandbox_timeout + 90):
            while not task.done():
                await asyncio.wait({task}, timeout=1)
                current = jobs.update(job["id"], token=token, allowed={"running"})
                if current is None and not task.done():
                    task.cancel()
            await task
    except asyncio.CancelledError:
        pass
    except AnalysisFailure:
        raise
    except TimeoutError as exc:
        raise AnalysisFailure("Analysis exceeded its execution time limit. Narrow the script and retry.") from exc
    except Exception as exc:
        status = getattr(exc, "status_code", None)
        name = type(exc).__name__
        if name == "FileNotFoundException":
            raise AnalysisFailure("The script did not write /home/user/result.json. Use the output schema shown in the Python editor.") from exc
        if name in ("TimeoutException", "SandboxNotRunningException"):
            raise AnalysisFailure("The sandbox or execution timed out. Reduce the calculation and retry.") from exc
        if status in (401, 402, 403) or name == "AuthenticationException":
            raise AnalysisFailure("E2B rejected the key or account credits. Check E2B_API_KEY and the E2B dashboard.") from exc
        if status in (400, 404, 422) or name == "InvalidArgumentException":
            raise AnalysisFailure("E2B rejected the sandbox configuration. Check the installed SDK and account configuration.") from exc
        raise AnalysisFailure("E2B sandbox or file operation failed. Check account credits and connectivity, then retry.", True) from exc
    finally:
        if not task.done():
            task.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await task
        if sandbox:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(asyncio.shield(sandbox.kill()), timeout=10)
