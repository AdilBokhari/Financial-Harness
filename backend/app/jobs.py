"""Durable job state and an outbox. Redis carries IDs; SQLite owns results."""

import asyncio
import json
import time
import uuid
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .market import MarketError

TERMINAL = {"complete", "failed", "cancelled"}


class AnalysisInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["projection", "risk", "scenario", "python"] = "projection"
    symbols: list[str] = Field(default_factory=lambda: ["AAPL"], min_length=1, max_length=3)
    horizon: int = Field(default=63, ge=5, le=252)
    investment: float = Field(default=10000, gt=0, le=100000000, allow_inf_nan=False)
    annual_return: float = Field(default=8, ge=-90, le=100, allow_inf_nan=False)
    shock_percent: float = Field(default=-10, ge=-90, le=200, allow_inf_nan=False)
    code: str = Field(default="", max_length=16000)
    title: str = Field(default="", max_length=120)

    @model_validator(mode="after")
    def validate_inputs(self):
        self.symbols = [s.strip().upper() for s in self.symbols]
        if len(set(self.symbols)) != len(self.symbols):
            raise ValueError("Choose distinct Nasdaq symbols.")
        if self.kind == "python" and not self.code.strip():
            raise ValueError("Python analysis requires a script.")
        if self.kind != "python" and self.code:
            raise ValueError("Scripts are accepted only for Python analyses.")
        return self


def utcnow():
    return datetime.now(UTC).isoformat()


class JobStore:
    def __init__(self, store):
        self.store = store
        self.db = store.db
        self.db.execute("""CREATE TABLE IF NOT EXISTS analysis_jobs (
            id TEXT PRIMARY KEY, status TEXT NOT NULL, document TEXT NOT NULL,
            updated REAL NOT NULL, token TEXT)""")
        if "user_id" not in {row[1] for row in self.db.execute("PRAGMA table_info(analysis_jobs)")}:
            self.db.execute("ALTER TABLE analysis_jobs ADD COLUMN user_id TEXT")
        self.db.execute("CREATE INDEX IF NOT EXISTS analysis_jobs_user ON analysis_jobs(user_id, updated)")
        self.db.commit()

    def get(self, key, user_id=None):
        row = self.db.execute("SELECT document FROM analysis_jobs WHERE id=?" +
                              (" AND user_id=?" if user_id is not None else ""),
                              (key, user_id) if user_id is not None else (key,)).fetchone()
        return json.loads(row[0]) if row else None

    def list(self, user_id):
        rows = self.db.execute("SELECT document FROM analysis_jobs WHERE user_id=? ORDER BY updated DESC LIMIT 100",
                               (user_id,)).fetchall()
        result = []
        for row in rows:
            job = json.loads(row[0])
            summary = {k: v for k, v in job.items() if k not in ("result", "dataset", "code", "sources", "logs", "events")}
            summary["input"] = {k: v for k, v in job["input"].items() if k != "code"}
            result.append(summary)
        return result

    def create(self, body: AnalysisInput, user_id=None):
        now = utcnow()
        job = {"id": uuid.uuid4().hex, "status": "queued", "input": body.model_dump(),
               "title": body.title or f"{', '.join(body.symbols)} · {body.kind.title()}",
               "created": now, "updated": now, "progress": 0, "stage": "Waiting for worker",
               "attempts": 0, "max_attempts": 3, "error": None, "result": None,
               "code": None, "dataset": None, "sources": [], "sandbox_id": None,
               "events": [{"at": now, "message": "Analysis queued"}]}
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            count = self.db.execute("SELECT COUNT(*) FROM analysis_jobs WHERE status NOT IN ('complete','failed','cancelled')").fetchone()[0]
            if count >= 8:
                raise MarketError("Eight analyses are already queued or running. Wait or cancel one.", 429)
            self.db.execute("INSERT INTO analysis_jobs (id, status, document, updated, token, user_id) VALUES (?, ?, ?, ?, NULL, ?)",
                            (job["id"], "queued", json.dumps(job, allow_nan=False), time.time(), user_id))
        return job

    def update(self, key, *, token=None, allowed=None, event=None, **changes):
        """Compare-and-set under a short transaction; cancelled/old attempts cannot publish."""
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            row = self.db.execute("SELECT document, token FROM analysis_jobs WHERE id=?", (key,)).fetchone()
            if row is None or (token is not None and row[1] != token):
                return None
            job = json.loads(row[0])
            if allowed is not None and job["status"] not in allowed:
                return None
            job.update(changes, updated=utcnow())
            if event:
                job["events"] = (job["events"] + [{"at": utcnow(), "message": event}])[-80:]
            self.db.execute("UPDATE analysis_jobs SET status=?, document=?, updated=? WHERE id=?",
                            (job["status"], json.dumps(job, allow_nan=False), time.time(), key))
        return job

    def claim(self, key):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            row = self.db.execute("SELECT document FROM analysis_jobs WHERE id=?", (key,)).fetchone()
            if not row:
                return None
            job = json.loads(row[0])
            if job["status"] not in ("queued", "retrying") or job.get("retry_at", 0) > time.time():
                return None
            token = uuid.uuid4().hex
            job.update(status="running", attempts=job["attempts"] + 1, progress=5,
                       stage="Loading observed daily prices", updated=utcnow(), error=None,
                       sandbox_id=None, result=None)
            self.db.execute("UPDATE analysis_jobs SET status='running', document=?, updated=?, token=? WHERE id=?",
                            (json.dumps(job), time.time(), token, key))
        return job, token

    def cancel(self, key):
        return self.update(key, allowed={"queued", "running", "retrying"}, status="cancelled",
                           stage="Cancelled", event="Cancellation requested; sandbox cleanup follows")

    def delete(self, key):
        # Missing records invalidate every attempt token. Workers notice this in
        # their ownership check and clean up; queued duplicate IDs become no-ops.
        with self.db:
            cursor = self.db.execute("DELETE FROM analysis_jobs WHERE id=?", (key,))
        return cursor.rowcount > 0

    def retry(self, key):
        return self.update(key, allowed={"failed", "cancelled"}, status="queued", attempts=0,
                           progress=0, stage="Waiting for worker", retry_at=0, error=None,
                           result=None, sandbox_id=None, event="Manual retry queued")


class JobService:
    def __init__(self, settings, store, market):
        self.settings, self.jobs, self.market = settings, JobStore(store), market

    async def publish(self, key):
        from .worker import celery_app
        def dispatch():
            celery_app.send_task("meridian.analysis", args=[key], retry=False)
        try:
            await asyncio.to_thread(dispatch)
        except Exception:
            # SQLite is the outbox. The periodic dispatcher retries delivery after recovery.
            self.jobs.update(key, allowed={"queued"}, stage="Saved; waiting for queue connection")

    async def submit(self, body: AnalysisInput, user_id=None):
        if not self.settings.e2b_api_key.get_secret_value():
            raise MarketError("Add E2B_API_KEY to .env and restart the app and worker.", 503)
        for symbol in body.symbols:
            await self.market.asset(symbol)
        job = self.jobs.create(body, user_id)
        await self.publish(job["id"])
        return self.jobs.get(job["id"])
