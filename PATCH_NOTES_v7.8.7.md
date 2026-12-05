# X-WALLET v7.8.7 — Telegram login restore and attendance employee filter

## Requested changes only
- Restored the established Telegram login API contract: `begin_login()` returns the `phone_code_hash` string and `/api/admin/telegram/begin` wraps it as `{phone_code_hash: ...}`.
- Telegram login now uses the standard `send_code_request(phone)` flow only. No `force_sms`, SMS fallback button, SMS resend endpoint, or SMS resend handler remains.
- Kept the existing Telegram code + optional Telegram 2-step password authorization flow and post-login employee owner binding unchanged.
- Added `online_service` to the attendance employee filter so Online Service staff can appear in employee attendance filtering and records.
- No changes to chat history, message sync, avatar handling, admin dashboard layout, employee roles, or existing Telegram sessions.

## Attendance architecture / deployment check
- Attendance events are received from the separately deployed Bot A service at `POST /api/integrations/attendance/events`.
- Keep the existing Bot A Railway service running. Both services must have the same `ATTENDANCE_INGEST_SECRET`; Bot A must push `/break` and `/back` events to the X-WALLET endpoint. The X-WALLET app itself does not poll Bot A.
- Keep existing database, Railway Volume, `JWT_SECRET`, `SESSION_ENCRYPTION_KEY`, `TELEGRAM_API_ID`, `TELEGRAM_API_HASH`, and attendance secrets unchanged.
