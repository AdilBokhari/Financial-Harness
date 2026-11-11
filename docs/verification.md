# Part 1 verification

Verified on 11 November 2026 using the supplied Alpaca account. No orders or paid model/sandbox calls were made.

## Automated checks

- 15 backend tests passed: Nasdaq validation across API boundaries, snapshot calculations/missing data, persisted watchlists, local origin guard, history pagination and cache invalidation, regular-session filtering, Wilder RSI reference, EMA/SMA/MACD warm-up alignment, stream error codes, bounded fanout and one upstream connection delivering observed frames to multiple clients.
- React/TypeScript production build passed on Windows and inside the Docker frontend stage.
- Docker Compose configuration validation passed.
- Final Docker image built successfully and the app started healthy on `127.0.0.1:3000`.
- The full real-provider smoke script passed against the Docker container, including all six history ranges and IEX authentication/subscription.
- Runtime checks confirmed UID 10001, a persistent SQLite database, no `/app/.env` in the image and no Gemini/E2B credentials passed to the Part 1 container.

## Actual provider checks

The real-provider smoke script verified:

- Backend serves built frontend HTML, JavaScript and CSS successfully.
- Alpaca directory returned 5,607 active Nasdaq listings at verification time.
- Watchlist and market clock returned successfully.
- AAPL/MSFT/QQQ snapshot request succeeded.
- AAPL charts returned observed bars for all six ranges: 1D, 1W, 1M, 3M, 6M and 1Y.
- IBM history was rejected with HTTP 404 because its listing exchange is not Nasdaq.
- The actual IEX websocket authenticated and acknowledged subscriptions.

The regular market session was closed during these checks. Authentication and subscription are verified; a new live trade during an open session has not been observed as part of this run. The receive/fanout path was separately exercised with controlled upstream frames in automated tests.

## Browser limitation

Visual/interactive browser verification could not run: the computer-use tool stopped because URL policy enforcement is unsupported for the available Windows Firefox browser. No alternative browser automation was used to bypass that restriction. Frontend type checking, production compilation and HTTP asset serving were verified, but chart rendering, responsive layout and mouse/keyboard flows still require a normal browser inspection.

The repeatable checks are documented in `README.md` and `scripts/smoke.py`.
