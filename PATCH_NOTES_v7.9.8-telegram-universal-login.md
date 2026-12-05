# X-WALLET V7.9.8 — Universal Telegram Login Input/Diagnostics Patch

Scope: Telegram personal-account login input normalization and honest delivery diagnostics only. No Online Service role, permissions, employee routing, Chatting, history, attendance, or database schema changes.

## Changes

1. Normalize international phone input from any country to `+` followed by digits. Spaces, parentheses, periods, and hyphens are accepted as formatting. No country is hard-coded.
2. Reject malformed plus signs, alphabetic input, extensions, and numbers outside the 8–15 digit international range before calling Telegram.
3. Preserve the real Telethon `client.send_code_request(phone)` flow and the exact client/challenge for the subsequent `sign_in` step. This avoids changing the Telegram authorization RPC sequence without evidence that the RPC itself is wrong.
4. Add explicit logging of Telegram's `next_type` and timeout while continuing to avoid logging full phone numbers, codes, `phone_code_hash`, API hash, or session strings.
5. Update the admin confirmation text to distinguish `auth.sendCode` acceptance from message delivery. Telegram does not expose a delivery receipt for the app notification route.
6. Add tests for US (+1), Myanmar (+95), China (+86), formatting normalization, and malformed numbers.

## Important limitation

A successful `auth.sendCode` response with `SentCodeTypeApp` proves Telegram accepted the login-code request and selected in-app delivery. It does not prove Telegram delivered a service message to a device. Telegram chooses delivery method and may suppress, delay, or redirect codes based on account state, anti-abuse rules, and active sessions. No client-side patch can force Telegram to deliver a code or override its selected route. Verify real delivery and successful `sign_in` on Railway with a test account before treating this as production-verified.
