# X-WALLET v7.9.8 — responsiveness and database concurrency patch

Scope: performance/concurrency repair only. Existing roles, permissions, Telegram account/session data, employee workflows, attendance configuration, customer history, and UI layout are retained.

## Changes

1. `POST /api/customers/{id}/read` now performs an atomic PostgreSQL/SQLite upsert on `(customer_id, user_id)`. This removes the SELECT-then-INSERT race that produced `uq_read_state` duplicate-key exceptions during concurrent inbox polling/customer opening.
2. Admin stats now loads only the latest presence row per user and caps the audit activity scan at the latest 500 rows instead of reading the entire presence/audit history on every refresh.
3. PostgreSQL connection pool defaults are adjusted to 8 persistent + 4 overflow connections with a 4-second pool wait ceiling. These remain configurable with `DB_POOL_SIZE`, `DB_MAX_OVERFLOW`, and `DB_POOL_TIMEOUT`.
4. The browser API helper shows an immediate spinner on the button that initiated a request. Requests are deliberately not aborted at five seconds: aborting a write while the server is processing it can create an ambiguous result or duplicate action on retry.
5. Admin page refresh calls are coalesced so repeated clicks/navigation do not launch duplicate full admin refreshes at the same time.
6. `/api/health` reports version `7.9.8`.

## Validation

- Python source compilation: passed (`python -m py_compile app/*.py`).
- Browser JavaScript syntax: passed (`node --check`).
- Pytest could not be run in this offline build environment because the runtime dependencies (starting with `python-jose`) are not installed and package downloads are unavailable. Run the full test suite after Railway builds the project dependencies.

## Important limitation

This patch improves immediate click feedback, removes a confirmed database race, and reduces avoidable admin query work. It cannot guarantee every remote Telegram RPC or external network operation completes in under five seconds; those operations depend on Telegram/Railway network latency. Such actions now show progress immediately rather than appearing inert.


## Telegram phone validation hotfix

- Fixed international phone digit extraction in `app/telegram_service.py`. The previous regular expression was double-escaped (`r'\\\\D'`), so valid international numbers could be rejected before Telethon `auth.sendCode` was called.
- Removed the backend rejection of valid non-app `SentCode` responses. Telegram itself chooses the delivery route; the CRM now retains the returned `phone_code_hash` and displays the code-entry challenge for any supported Telegram route instead of throwing the challenge away. This does not add an SMS button or request an SMS fallback.
- Restored the actual delivery type from the encrypted challenge row after a server restart, instead of incorrectly assuming every restored challenge used the app route.
- This is independent of the Online Service role/permission feature. Online Service role routing and employee access logic were left unchanged.
- Added `tests/test_telegram_phone_validation.py` to cover Myanmar (+95), US (+1), and minimum-length international number parsing.
- This patch does not guarantee Telegram will choose the in-app code route or deliver a code; that remains controlled by Telegram. The real `auth.sendCode` response must be checked on Railway with a real account.

## Telegram destination visibility follow-up
- The Telegram begin-login response now returns only a masked destination (`phone_masked`).
- The super-admin confirmation modal displays the exact masked destination used by the backend, making stale/wrong phone input visible before the operator checks Telegram.
- No Online Service routes, roles, permissions, or employee/chatting behavior were changed.
- This is a diagnostic/UI correctness improvement; Telegram `SentCodeTypeApp` still means Telegram accepted an app-delivery route and does not provide a delivery receipt.
