# X-WALLET v7.9.8 — Telegram authorization completion diagnostics

Scope: Telegram personal-account authorization only. No employee, Chatting, Finding, Online Service, attendance, database schema, or other business behavior changed.

## Changes
- Kept the existing MTProto `send_code_request()` flow. The current project already receives `SentCodeTypeApp` from Telegram for app-based code delivery; Telegram chooses the delivery route.
- Kept the same in-memory Telethon client and exact `phone_code_hash` from `begin` through `complete`; no second client or second sendCode request is created during completion.
- Added explicit completion-stage logs for Telegram RPC failures without logging the full phone number, code, hash, API hash, or session.
- Added actionable handling for invalid/expired codes, banned numbers, flood waits, and Telegram auth-restart responses. Invalid-code attempts do not discard the pending challenge.
- Added numeric-code validation before calling Telegram.

## Verification limits
- Python syntax compilation passed for `app/telegram_service.py` and `app/main.py`.
- Full pytest could not run in this environment because runtime dependencies (including Telethon and python-jose) are not installed here.
- This patch cannot force Telegram to deliver a service notification to another logged-in device. `SentCodeTypeApp` confirms Telegram selected its in-app route, not that a device received the message. Only Telegram controls that delivery.
