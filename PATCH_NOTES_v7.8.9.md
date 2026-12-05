# X-WALLET v7.8.9 — Telegram login delivery diagnostics and binding flow

## Scope
This patch is limited to the Telegram personal-account login-code request and completion flow. It does not change chat workbench, Online Service inbox behavior, history sync, avatar sync, employee permissions, attendance, or existing stored Telegram sessions.

## Changes
- Keep the standard Telethon `send_code_request(phone)` flow. No `force_sms`, SMS fallback button, or SMS resend endpoint is added.
- Return Telegram's actual `SentCode.type`, `next_type`, and timeout alongside the existing `phone_code_hash` response field.
- The admin UI now distinguishes an accepted Telegram code request from confirmed delivery, and displays the delivery channel Telegram actually selected.
- The UI no longer says that an in-app service notification was sent unless Telegram's response is `SentCodeTypeApp`.
- Add server-side, secret-safe diagnostics showing only the masked phone number and Telegram response type; never log the code, phone_code_hash, API hash, or Session.
- Supersede and disconnect a previous pending login client for the same phone when a fresh request is made, preventing stale challenges from being used accidentally.
- Increase request timeouts modestly to reduce false timeouts on slow connections.
- Preserve the existing `phone_code_hash` key and the existing code-then-optional-2FA authorization sequence.

## Important Telegram behavior
Telegram chooses the permitted delivery channel for each login request. The application does not force SMS. If Telegram returns `SentCodeTypeSms` (or another non-app type), the UI now reports that fact instead of claiming that a code was sent to Telegram service notifications. The application cannot force Telegram to deliver an in-app code when Telegram's own response selects another method.

## Deployment
- Deploy this project on the existing Railway service.
- Keep the existing PostgreSQL database, Railway Volume, `JWT_SECRET`, `SESSION_ENCRYPTION_KEY`, `TELEGRAM_API_ID`, and `TELEGRAM_API_HASH` unchanged.
- Do not delete or recreate Telegram sessions.
- After clicking Send Code, check the UI's reported delivery channel and Railway logs for `telegram login code request accepted`.
- Never share Telegram login codes, phone_code_hash values, API HASH, or StringSession.

## Checks
- Python compileall passed.
- Node JavaScript syntax check passed.
- Live Telegram authorization and Railway integration have not been run in this build environment and must be verified after deployment.
