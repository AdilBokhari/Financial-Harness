import asyncio
import csv
import io
import json
import re
import time

from fastapi import APIRouter, Request
from fastapi.responses import Response

from .analysis_code import PYTHON_EXAMPLE
from .jobs import AnalysisInput
from .market import MarketError

router = APIRouter(prefix="/api/analyses")


def get_job(request, key):
    if not re.fullmatch(r"[a-f0-9]{32}", key):
        raise MarketError("Analysis not found.", 404)
    job = request.app.state.jobs.jobs.get(key, request.state.user["id"])
    if job is None:
        raise MarketError("Analysis not found.", 404)
    return job


@router.get("/status")
async def status(request: Request):
    settings = request.app.state.jobs.settings
    def check():
        from redis import Redis
        try:
            with Redis.from_url(settings.redis_url, socket_connect_timeout=1, socket_timeout=1) as client:
                connected = bool(client.ping())
                seen = client.get("meridian:worker-heartbeat")
                worker = bool(seen and time.time() - float(seen) < 90)
                return connected, worker
        except Exception:
            return False, False
    queue, worker = await asyncio.to_thread(check)
    return {"configured": bool(settings.e2b_api_key.get_secret_value()), "queue_connected": queue,
            "worker_online": worker, "sandbox": "E2B", "timeout_seconds": settings.sandbox_timeout,
            "python_example": PYTHON_EXAMPLE}


@router.get("")
async def list_jobs(request: Request):
    return {"analyses": request.app.state.jobs.jobs.list(request.state.user["id"])}


@router.post("", status_code=202)
async def submit(request: Request, body: AnalysisInput):
    return await request.app.state.jobs.submit(body, request.state.user["id"])


@router.get("/{key}")
async def detail(request: Request, key: str):
    return get_job(request, key)


@router.delete("/{key}")
async def delete(request: Request, key: str):
    get_job(request, key)
    if not request.app.state.jobs.jobs.delete(key):
        raise MarketError("Analysis not found.", 404)
    return {"deleted": key}


@router.post("/{key}/cancel")
async def cancel(request: Request, key: str):
    get_job(request, key)
    job = request.app.state.jobs.jobs.cancel(key)
    if job is None:
        raise MarketError("Only queued, running or retrying analyses can be cancelled.", 409)
    return job


@router.post("/{key}/retry", status_code=202)
async def retry(request: Request, key: str):
    get_job(request, key)
    job = request.app.state.jobs.jobs.retry(key)
    if job is None:
        raise MarketError("Only failed or cancelled analyses can be retried.", 409)
    await request.app.state.jobs.publish(key)
    return request.app.state.jobs.jobs.get(key)


@router.get("/{key}/download/{kind}")
async def download(request: Request, key: str, kind: str):
    job = get_job(request, key)
    if kind == "script":
        if not job.get("code"):
            raise MarketError("The worker has not prepared a script yet.", 409)
        text, media, extension = job["code"], "text/plain", "py"
    elif kind == "dataset":
        if not job.get("dataset"):
            raise MarketError("The worker has not saved the dataset yet.", 409)
        text, media, extension = json.dumps(job["dataset"], indent=2, allow_nan=False), "application/json", "json"
    elif kind == "result":
        text, media, extension = json.dumps(job, indent=2, allow_nan=False), "application/json", "json"
    elif kind == "csv":
        rows = (job.get("result") or {}).get("rows", [])
        if not rows:
            raise MarketError("This result has no table rows to export.", 409)
        columns = list(dict.fromkeys(k for row in rows for k in row))
        def safe(value):
            if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@", "\t", "\r")):
                return "'" + value
            return value
        buffer = io.StringIO()
        writer = csv.DictWriter(buffer, fieldnames=[safe(c) for c in columns])
        writer.writeheader()
        for row in rows:
            writer.writerow({safe(k): safe(v) for k, v in row.items()})
        text, media, extension = buffer.getvalue(), "text/csv", "csv"
    else:
        raise MarketError("Choose result, csv, script or dataset.", 404)
    return Response(text, media_type=media,
                    headers={"Content-Disposition": f'attachment; filename="analysis-{key}-{kind}.{extension}"'})
