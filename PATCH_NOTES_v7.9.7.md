# X-WALLET v7.9.7 — v7.7.4 Telegram auth merge + admin fixes

Base: the uploaded v7.9.6 project. The uploaded v7.7.4 Telegram login flow was reviewed and its Telethon login RPC sequence (`connect()` then `send_code_request(phone)`) is retained.

## Changes in this patch

- `app/telegram_service.py`: retain the exact connected Telethon client in `_pending` immediately after Telegram returns `phone_code_hash`. Saving the encrypted restart-recovery challenge to PostgreSQL is now best-effort. A DB persistence error no longer disconnects and discards an already-issued Telegram login challenge; the same live client can still complete `/api/admin/telegram/complete`.
- `app/main.py`: add an idempotent additive repair for missing Telegram account columns on older PostgreSQL/SQLite schemas; catch Telegram account profile DB lookup errors and return a diagnostic HTTP 503 instead of an unhandled ASGI exception.
- `app/main.py`: batch-load employee break states and active attendance events in `/api/admin/stats`, removing per-employee DB lookups that made the stats endpoint unnecessarily slow.
- `static/index.html`: remove the 4.5-second client abort that caused the exact `signal is aborted without reason` error in the Refresh Admin Data action; allow up to 20 seconds.
- `static/index.html`: all employee-facing roles (Chatting, Finding, Online Service) now consistently display `X-WALLET CHATTING` after login and refresh. Administrator and Super Administrator branding remain unchanged.

## Preserved

No changes were made to chat history, customer assignment, message sending, teams, staff creation, attendance logic, Online Service permissions, media handling, or the overall UI layout.

## Validation

- Python bytecode compilation: passed for all 10 Python files.
- Inline JavaScript syntax check (`node --check`): passed.
- Live Railway/PostgreSQL and Telegram RPC integration: not available in the build environment. Telegram's `SentCodeTypeApp` means Telegram accepted an in-app code request; Telegram does not provide a delivery/read receipt. Final real-account delivery and login must be verified on Railway.
