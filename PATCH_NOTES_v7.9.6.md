# X-WALLET v7.9.6 — Telegram account binding repair

Scope: Telegram personal-account binding/authentication only. No employee, team, attendance, Online Service, chat UI, customer, or message-history features were changed.

Changes:
- Restored the v7.8.4 Telethon login RPC sequence (`connect()` then `send_code_request(phone)`) without wrapping the send-code RPC in `asyncio.wait_for`, which could cancel an in-flight MTProto request.
- Kept Telegram's actual delivery-route reporting and the app-only policy. The server does not generate codes or claim delivery; non-app routes are reported as non-app and are not presented as successful app delivery.
- Persisted the pending phone, pre-auth StringSession, route, and expiry in the existing `telegram_login_challenges` table using the configured Fernet session-encryption key. No verification code is stored.
- Added recovery of an unexpired pending authorization from the encrypted database if the in-memory challenge is unavailable, then continues with Telegram's real `sign_in` flow.
- Preserved the existing `/api/admin/telegram/begin` and `/complete` API contract used by the current admin UI.

Validation:
- Python bytecode compilation passed for `app/telegram_service.py` and `app/main.py`.
- Full runtime/integration test against Telegram was not possible in this build environment because Telethon and live Telegram credentials/network are unavailable. A real binding must be verified after Railway deployment using a Telegram account controlled by the operator.
