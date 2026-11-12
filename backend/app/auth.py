"""Local accounts and revocable, opaque browser sessions stored in SQLite."""

import asyncio
import hashlib
import hmac
import re
import secrets
import sqlite3
import time
import uuid
from contextvars import ContextVar

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .market import MarketError

COOKIE = "meridian_session"
SESSION_SECONDS = 7 * 24 * 60 * 60
DEMO_EMAIL = "temp@mail.com"
DEMO_PASSWORD = "12345678"
current_user_id: ContextVar[str | None] = ContextVar("current_user_id", default=None)
current_session: ContextVar[str | None] = ContextVar("current_session", default=None)
router = APIRouter(prefix="/api/auth", tags=["accounts"])


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    derived = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=32768, r=8,
                             p=3, dklen=64, maxmem=64 * 1024 * 1024)
    return f"scrypt${salt}${derived.hex()}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        algorithm, salt, expected = encoded.split("$")
        if algorithm != "scrypt":
            return False
        derived = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=32768, r=8,
                                 p=3, dklen=64, maxmem=64 * 1024 * 1024)
        return hmac.compare_digest(derived.hex(), expected)
    except (ValueError, TypeError):
        return False


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def public_user(row) -> dict:
    return dict(zip(("id", "email", "name"), row[:3]))


class Accounts:
    def __init__(self, store):
        self.db = store.db
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS users (
                id TEXT PRIMARY KEY, email TEXT NOT NULL UNIQUE, name TEXT NOT NULL,
                password_hash TEXT NOT NULL, created REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS sessions (
                token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL, expires REAL NOT NULL);
            CREATE INDEX IF NOT EXISTS sessions_user ON sessions(user_id);
            CREATE TABLE IF NOT EXISTS auth_attempts (address TEXT NOT NULL, attempted REAL NOT NULL);
            CREATE INDEX IF NOT EXISTS auth_attempts_address ON auth_attempts(address, attempted);
        """)
        row = self.db.execute("SELECT id FROM users WHERE email=?", (DEMO_EMAIL,)).fetchone()
        if row is None:
            self.create_user(DEMO_EMAIL, "Demo researcher", hash_password(DEMO_PASSWORD))
            row = self.db.execute("SELECT id FROM users WHERE email=?", (DEMO_EMAIL,)).fetchone()
        # Preserve pre-account demo history without exposing it to new signups.
        with self.db:
            self.db.execute("UPDATE conversations SET user_id=? WHERE user_id IS NULL", (row[0],))
            self.db.execute("UPDATE analysis_jobs SET user_id=? WHERE user_id IS NULL", (row[0],))
            self.db.execute("DELETE FROM sessions WHERE expires<=?", (time.time(),))
        self.dummy_hash = hash_password(secrets.token_urlsafe(24))

    def create_user(self, email: str, name: str, password_hash: str):
        user_id = uuid.uuid4().hex
        try:
            with self.db:
                self.db.execute("INSERT INTO users VALUES (?, ?, ?, ?, ?)",
                                (user_id, email, name, password_hash, time.time()))
        except sqlite3.IntegrityError:
            raise MarketError("An account with this email already exists. Log in instead.", 409) from None
        return {"id": user_id, "email": email, "name": name}

    def attempt(self, address: str):
        now = time.time()
        with self.db:
            self.db.execute("DELETE FROM auth_attempts WHERE attempted<?", (now - 900,))
            count = self.db.execute("SELECT COUNT(*) FROM auth_attempts WHERE address=?", (address,)).fetchone()[0]
            if count >= 20:
                raise MarketError("Too many attempts. Try again in 15 minutes.", 429)
            self.db.execute("INSERT INTO auth_attempts VALUES (?, ?)", (address, now))

    def session(self, user_id: str, previous: str | None = None) -> str:
        token = secrets.token_urlsafe(32)
        with self.db:
            self.db.execute("DELETE FROM sessions WHERE expires<=?", (time.time(),))
            if previous:
                self.db.execute("DELETE FROM sessions WHERE token_hash=?", (token_hash(previous),))
            self.db.execute("INSERT INTO sessions VALUES (?, ?, ?)",
                            (token_hash(token), user_id, time.time() + SESSION_SECONDS))
        return token

    def user(self, token: str | None):
        if not token or len(token) > 128:
            return None
        row = self.db.execute("""SELECT u.id, u.email, u.name FROM sessions s
            JOIN users u ON u.id=s.user_id WHERE s.token_hash=? AND s.expires>?""",
            (token_hash(token), time.time())).fetchone()
        return public_user(row) if row else None

    def revoke(self, token: str | None):
        if token:
            with self.db:
                self.db.execute("DELETE FROM sessions WHERE token_hash=?", (token_hash(token),))


class Credentials(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=8, max_length=128)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value):
        value = value.strip().lower()
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", value):
            raise ValueError("Enter a valid email address.")
        return value


class Signup(Credentials):
    name: str = Field(min_length=1, max_length=80)

    @field_validator("name")
    @classmethod
    def name_not_blank(cls, value):
        value = value.strip()
        if not value:
            raise ValueError("Enter your name.")
        return value


def set_session(request, response, user):
    token = request.app.state.accounts.session(user["id"], request.cookies.get(COOKIE))
    response.set_cookie(COOKIE, token, max_age=SESSION_SECONDS, httponly=True,
                        secure=request.url.scheme == "https", samesite="strict", path="/")
    return {"user": user}


def limit(request):
    request.app.state.accounts.attempt(request.client.host if request.client else "local")


@router.post("/signup", status_code=201)
async def signup(request: Request, response: Response, body: Signup):
    limit(request)
    password_hash = await asyncio.to_thread(hash_password, body.password)
    user = request.app.state.accounts.create_user(body.email, body.name, password_hash)
    return set_session(request, response, user)


@router.post("/login")
async def login(request: Request, response: Response, body: Credentials):
    limit(request)
    accounts = request.app.state.accounts
    row = accounts.db.execute("SELECT id, email, name, password_hash FROM users WHERE email=?",
                              (body.email,)).fetchone()
    valid = await asyncio.to_thread(verify_password, body.password, row[3] if row else accounts.dummy_hash)
    if row is None or not valid:
        raise MarketError("Email or password is incorrect.", 401)
    return set_session(request, response, public_user(row))


@router.get("/me")
async def me(request: Request):
    user = request.app.state.accounts.user(request.cookies.get(COOKIE))
    if user is None:
        raise MarketError("Please log in to continue.", 401)
    return {"user": user}


@router.post("/logout")
async def logout(request: Request, response: Response):
    request.app.state.accounts.revoke(request.cookies.get(COOKIE))
    response.delete_cookie(COOKIE, path="/", httponly=True, samesite="strict")
    return {"ok": True}
