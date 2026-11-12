# Local accounts and separate research history

Open http://localhost:3000. The welcome screen offers **Log in** and **Create an account**. Signup asks for a name, email and password (at least eight characters), plus password confirmation, then opens the dashboard. Login returns to that account's saved research. The dashboard header displays the account and offers **Log out**.

The sample account is seeded automatically on startup:

- Email: `temp@mail.com`
- Password: `12345678`

**Use sample login** fills the login form; submit **Log in** to continue. Anyone using these sample credentials shares that sample account's history. Create distinct accounts for separate research.

## How it works

| Technology | Role |
| --- | --- |
| React / TypeScript | `Auth.tsx` checks the session before mounting the dashboard, renders welcome/login/signup forms, handles session expiry and logout, and clears the previous account's component state when identities change. |
| FastAPI | `auth.py` implements `/api/auth/signup`, `/login`, `/me` and `/logout`. Middleware requires authentication for conversations, Analysis lab endpoints and `/mcp/`. |
| Python standard library | `hashlib.scrypt` salts and hashes passwords (`N=32768`, `r=8`, `p=3`); `hmac.compare_digest` checks derived hashes. `secrets` creates random session tokens. No added service, API key or Python package is needed. |
| SQLite | `users` stores account details and password hashes. `sessions` stores SHA-256 hashes of opaque session tokens and expiry times. Conversations and analysis jobs have indexed `user_id` ownership columns. |
| Browser cookie | A seven-day `HttpOnly`, `SameSite=Strict` cookie carries the session token. HTTPS requests also receive `Secure`. Login rotates the browser's existing token; logout revokes it server-side and clears the cookie. Tokens are absent from JavaScript storage. |
| MCP | The harness forwards the current session through the official Streamable HTTP transport. Request context determines ownership for `start_analysis` and `analysis_result`; identity is absent from model prompts and tool arguments. |
| Celery / Redis / E2B | Jobs retain database ownership while workers execute by job ID. Workers fetch shared public market history without a user session. Browser and MCP access to saved inputs, datasets, scripts, logs and results still requires the job owner. |

An authenticated user can list and create only their own conversations and analyses. Fetching another account's known ID returns **404**, including message sending, cancellation, retries, deletion and every analysis download. Unauthenticated private requests return **401**. Successful login and signup return only the public user ID, email and name.

The server validates and normalizes emails, validates password/name lengths, rejects duplicate emails, uses a generic invalid-login message and limits login/signup attempts to 20 per client address in 15 minutes. Mutation requests reject cross-site browser requests and mismatched/nonlocal origins. API responses disable caching. Proxy headers do not control the rate-limit address.

Only the selected conversation ID is stored in browser storage, keyed by user ID. Account changes notify other tabs so they reload their session; focus checks and private API 401 responses also refresh login state. Logout unmounts the dashboard and its chat stream.

## Existing data and local operation

Startup adds ownership columns to existing databases without dropping tables. Existing unowned conversations and analyses are assigned to the sample account. New signups start with empty research history. Accounts, session hashes and ownership persist in the existing `market-data` Docker volume through rebuilds and restarts.

The stock catalog, quotes, shared watchlist, market caches and upstream IEX connection are still shared local market resources. They do not contain private conversations or analysis results. Market APIs remain available for the background worker and local data clients. This local demo has no email delivery, verification, password recovery or account-management screen.

Run the app as before with `docker compose up --build -d --wait`. Live research and sandbox smoke scripts now log into the sample account before accessing private APIs. External Gemini/E2B tests still consume their normal provider quotas.

## Verification

`tests/test_auth.py` covers sample login, signup and validation, duplicate/incorrect credentials, session rotation, revocation, expiry, persistence after restart, origin protection, rate limiting, migration from an old database, and two-user isolation across conversation/analysis APIs and real MCP handlers. Existing integration tests now authenticate before using private APIs.

Run `uv run pytest -q` and `npm.cmd --prefix frontend run build` on Windows (or `npm --prefix frontend run build` on other platforms). A manual browser check should cover welcome → signup/login → dashboard → research → logout → another account, plus refresh, multiple tabs and a narrow viewport.
