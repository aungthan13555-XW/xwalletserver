# X-WALLET v7.9.0 — Telegram real-code request diagnostics

This patch is based on the user-uploaded v7.8.9 source package and is narrowly scoped to Telegram personal-account authorization.

## What changed
- Keep the real Telethon `client.send_code_request(phone)` call. No fake success response, hard-coded delivery claim, forced SMS, or SMS fallback UI is added.
- Add safe, correlated server logs at the admin endpoint and around Telegram connection / `auth.sendCode` RPC execution.
- Return `request_id`, `endpoint_trace_id`, and `telegram_request_accepted` alongside Telegram's actual `SentCode.type`, `next_type`, timeout, and `phone_code_hash`.
- Distinguish "Telegram RPC accepted the request" from actual message delivery. The UI shows the exact returned delivery type and trace ID.
- Correct phone digit normalization in the masked-phone helper.
- Keep the existing code-then-optional-2FA sign-in sequence and encrypted Session persistence unchanged.
- No changes to Chatting, Online Service workspace, customer history, avatars, attendance, admin permissions, or other business workflows.

## Railway verification
After deploying, click Send Code once and search Deploy Logs for:
- `telegram begin endpoint reached`
- `telegram login [...] calling Telegram auth.sendCode`
- `telegram login [...] Telegram RPC accepted`
- or `telegram login [...] failed at ...`

The endpoint trace ID shown in the UI can be matched with the endpoint logs. If there is no `telegram begin endpoint reached` line, the browser request did not reach this deployed endpoint. If Telegram returns a non-app `SentCode.type`, Telegram—not this application—selected that delivery method. The application does not claim the code was delivered merely because the RPC returned successfully.

## Validation
- Python source compilation: passed.
- Inline JavaScript syntax check: passed.
- Telethon live authorization and actual delivery: not testable without the user's Railway credentials and a real Telegram phone/account; must be verified in Railway.
