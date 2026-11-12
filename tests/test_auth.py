"""Account flow, session revocation and HTTP/MCP tenant isolation."""

import json
import sqlite3
import time
from types import SimpleNamespace

import httpx
from fastapi.testclient import TestClient
from mcp import Client

from backend.app.auth import COOKIE, Accounts, current_user_id, token_hash
from backend.app.config import Settings
from backend.app.jobs import AnalysisInput, JobStore
from backend.app.main import create_app
from backend.app.mcp_server import make_mcp
from backend.app.storage import Store


def app_for(tmp_path):
    return create_app(Settings(_env_file=None, data_dir=tmp_path, e2b_api_key="test"),
                      httpx.MockTransport(lambda _: httpx.Response(503)))


def login(client, email="temp@mail.com", password="12345678"):
    response = client.post("/api/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    return response


def signup(client, email="second@example.com"):
    response = client.post("/api/auth/signup", json={"email": email, "name": "Second researcher", "password": "a-secret-123"})
    assert response.status_code == 201, response.text
    return response.json()["user"]


def test_sample_login_cookie_revocation_and_expiration(tmp_path):
    app = app_for(tmp_path)
    with TestClient(app) as client:
        assert client.get("/api/auth/me").status_code == 401
        for method, path in [("get", "/api/conversations"), ("post", "/api/conversations"),
                             ("get", "/api/analyses"), ("get", "/api/analyses/status"), ("post", "/mcp/")]:
            assert getattr(client, method)(path).status_code == 401
        response = login(client)
        assert response.json()["user"]["email"] == "temp@mail.com"
        assert set(response.json()["user"]) == {"id", "email", "name"}
        cookie = response.headers["set-cookie"].lower()
        assert "httponly" in cookie and "samesite=strict" in cookie and "max-age=604800" in cookie
        token = client.cookies.get(COOKIE)
        assert app.state.store.db.execute("SELECT token_hash FROM sessions").fetchone()[0] == token_hash(token)
        assert client.get("/api/auth/me").status_code == 200
        assert client.post("/api/auth/logout").status_code == 200
        assert client.get("/api/auth/me").status_code == 401
        assert app.state.accounts.user(token) is None
        login(client)
        with app.state.store.db:
            app.state.store.db.execute("UPDATE sessions SET expires=?", (time.time() - 1,))
        assert client.get("/api/conversations").status_code == 401
        assert client.get("/api/auth/me").status_code == 401


def test_signup_validation_duplicate_credentials_session_rotation_and_restart(tmp_path):
    app = app_for(tmp_path)
    with TestClient(app) as client:
        user = signup(client, " SECOND@EXAMPLE.COM ")
        assert user["email"] == "second@example.com"
        first_token = client.cookies.get(COOKIE)
        assert client.get("/api/auth/me").json()["user"] == user
        login(client, "second@example.com", "a-secret-123")
        assert client.cookies.get(COOKIE) != first_token
        assert app.state.accounts.user(first_token) is None
        assert client.post("/api/auth/signup", json={"email": user["email"], "name": "Other", "password": "12345678"}).status_code == 409
        assert client.post("/api/auth/login", json={"email": user["email"], "password": "wrong-password"}).status_code == 401
        assert client.post("/api/auth/login", json={"email": "unknown@example.com", "password": "wrong-password"}).json() == {"detail": "Email or password is incorrect."}
        for update in ({"password": "short"}, {"email": "invalid"}, {"name": "  "}, {"user_id": user["id"]}):
            body = {"email": "third@example.com", "name": "Third", "password": "12345678", **update}
            assert client.post("/api/auth/signup", json=body).status_code == 422
        stored = app.state.store.db.execute("SELECT password_hash FROM users WHERE id=?", (user["id"],)).fetchone()[0]
        assert "a-secret-123" not in stored and stored.startswith("scrypt$")
        token = client.cookies.get(COOKIE)
    with TestClient(app_for(tmp_path)) as restarted:
        restarted.cookies.set(COOKIE, token)
        assert restarted.get("/api/auth/me").json()["user"] == user
        login(restarted, user["email"], "a-secret-123")


def test_two_users_cannot_read_write_cancel_delete_or_export_each_others_history(tmp_path):
    app = app_for(tmp_path)
    with TestClient(app) as client:
        owner = login(client).json()["user"]
        thread = client.post("/api/conversations").json()["id"]
        app.state.store.save_message(thread, "user", {"text": "Private research"})
        async def asset(symbol):
            return {"symbol": symbol}
        async def publish(key):
            pass
        app.state.jobs.market.asset, app.state.jobs.publish = asset, publish
        analysis = client.post("/api/analyses", json={"kind": "risk"}).json()["id"]
        assert app.state.jobs.jobs.get(analysis, owner["id"])
        second = signup(client)
        assert client.get("/api/conversations").json() == {"conversations": []}
        assert client.get("/api/analyses").json() == {"analyses": []}
        for method, path in [("get", f"/api/conversations/{thread}"), ("delete", f"/api/conversations/{thread}"),
                             ("post", f"/api/conversations/{thread}/cancel"),
                             ("get", f"/api/analyses/{analysis}"), ("delete", f"/api/analyses/{analysis}"),
                             ("post", f"/api/analyses/{analysis}/cancel"), ("post", f"/api/analyses/{analysis}/retry")]:
            assert getattr(client, method)(path).status_code == 404, path
        assert client.post(f"/api/conversations/{thread}/messages", json={"text": "intrude"}).status_code == 404
        for kind in ("result", "csv", "dataset", "script"):
            assert client.get(f"/api/analyses/{analysis}/download/{kind}").status_code == 404
        second_thread = client.post("/api/conversations").json()["id"]
        second_analysis = client.post("/api/analyses", json={"kind": "scenario"}).json()["id"]
        assert app.state.jobs.jobs.get(second_analysis, second["id"])
        assert client.get(f"/api/conversations/{second_thread}").status_code == 200
        login(client)
        assert [c["id"] for c in client.get("/api/conversations").json()["conversations"]] == [thread]
        assert [j["id"] for j in client.get("/api/analyses").json()["analyses"]] == [analysis]
        assert client.get(f"/api/conversations/{thread}").json()["messages"][0]["text"] == "Private research"
        assert client.get(f"/api/conversations/{second_thread}").status_code == 404
        assert client.delete(f"/api/analyses/{second_analysis}").status_code == 404


def test_existing_database_migrates_history_to_sample_only(tmp_path):
    db = sqlite3.connect(tmp_path / "market.db")
    db.execute("CREATE TABLE conversations (id TEXT PRIMARY KEY, title TEXT, created TEXT, updated TEXT)")
    db.execute("INSERT INTO conversations VALUES ('legacy', 'Saved research', 'before', 'before')")
    db.execute("CREATE TABLE analysis_jobs (id TEXT PRIMARY KEY, status TEXT, document TEXT, updated REAL, token TEXT)")
    db.execute("INSERT INTO analysis_jobs VALUES ('legacy', 'complete', ?, 1, NULL)",
               (json.dumps({"id": "legacy", "input": {}, "status": "complete"}),))
    db.commit()
    db.close()
    with TestClient(app_for(tmp_path)) as client:
        login(client)
        assert client.get("/api/conversations").json()["conversations"][0]["id"] == "legacy"
        assert client.get("/api/analyses").json()["analyses"][0]["id"] == "legacy"
        signup(client)
        assert client.get("/api/conversations").json()["conversations"] == []
        assert client.get("/api/analyses").json()["analyses"] == []


def test_login_rate_limit_and_cross_origin_guard(tmp_path):
    with TestClient(app_for(tmp_path)) as client:
        body = {"email": "temp@mail.com", "password": "12345678"}
        for origin in ("https://evil.example", "http://localhost:9001"):
            assert client.post("/api/auth/login", json=body, headers={"Origin": origin}).status_code == 403
        assert client.post("/api/auth/signup", json={}, headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
        login(client)
        assert client.post("/api/auth/logout", headers={"Origin": "https://evil.example"}).status_code == 403
        assert client.get("/api/auth/me").status_code == 200
        for _ in range(19):
            client.app.state.accounts.attempt("testclient")
        assert client.post("/api/auth/login", json=body).status_code == 429


async def test_mcp_analysis_tools_scope_identity_without_model_arguments(tmp_path):
    store = Store(tmp_path)
    jobs = JobStore(store)
    accounts = Accounts(store)
    demo = accounts.db.execute("SELECT id FROM users WHERE email='temp@mail.com'").fetchone()[0]
    private = jobs.create(AnalysisInput(), demo)
    submissions = []
    async def submit(body, user_id):
        submissions.append(user_id)
        return jobs.create(body, user_id)
    service = SimpleNamespace(jobs=jobs, submit=submit)
    server = make_mcp(lambda: None, lambda: service, current_user_id.get)
    token = current_user_id.set("another-user")
    try:
        async with Client(server) as client:
            result = await client.call_tool("analysis_result", {"job_id": private["id"]})
            assert result.is_error and "not found" in result.content[0].text
            result = await client.call_tool("start_analysis", {"symbols": ["AAPL"], "kind": "risk"})
            assert not result.is_error and submissions == ["another-user"]
            key = result.structured_content["data"]["id"]
            assert jobs.get(key, "another-user") and not jobs.get(key, demo)
    finally:
        current_user_id.reset(token)
        store.close()


def test_authenticated_mcp_http_uses_only_the_session_owner(tmp_path):
    app = app_for(tmp_path)
    with TestClient(app, base_url="http://127.0.0.1:3000") as client:
        owner = login(client).json()["user"]["id"]
        private = app.state.jobs.jobs.create(AnalysisInput(), owner)["id"]
        old_token = client.cookies.get(COOKIE)
        headers = {"Accept": "application/json, text/event-stream", "MCP-Protocol-Version": "2025-11-25"}
        initialize = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "auth-test", "version": "1"}}}
        assert client.post("/mcp/", json=initialize, headers=headers).status_code == 200
        message = {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "analysis_result", "arguments": {"job_id": private}}}
        assert not client.post("/mcp/", json=message, headers=headers).json()["result"].get("isError")
        signup(client)
        assert client.post("/mcp/", json=message, headers=headers).json()["result"]["isError"]
        # Signing into a different account revokes the old browser token, also for MCP.
        assert client.post("/mcp/", json=message, headers={**headers, "Authorization": f"Bearer {old_token}"}).status_code == 401
