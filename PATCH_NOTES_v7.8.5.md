# X-WALLET v7.8.5 — Chat history and Online Service binding fix

## Fixes
- Chat history text now renders as soon as the messages API returns. Telegram media recovery/downloads run in the background and no longer block the conversation pane in the loading state.
- Employee selector options now include active `online_service` accounts, including the pre-connect employee selector and post-connect account-owner binding selector.
- Online Service employee auto-team matching recognizes both `Online Service` and the existing legacy team name `Service`.
- Telegram connect form validates the international phone number, clears stale challenge state before requesting a new code, checks that Telegram returned a challenge hash, and explains that Telegram may deliver the code in the official Telegram app rather than SMS.
- Existing account sessions, customer assignments, message history, and database records are preserved.

## Deployment notes
- Replace the application code with this package and deploy on Railway.
- Keep the existing PostgreSQL database, Railway Volume, `TELEGRAM_API_ID`, `TELEGRAM_API_HASH`, `SESSION_ENCRYPTION_KEY`, and JWT secret unchanged.
- After deployment, select an Online Service employee in the `绑定员工账号` dropdown before sending the Telegram login code. Complete the code and optional 2FA flow; the new Telegram account will then be assigned to that employee.
- If the code request still fails, inspect Railway application logs for the Telegram RPC error and verify Telegram API credentials and phone format.

## Validation
- Python compile and JavaScript syntax checks are run during packaging. Live Telegram authorization and Railway runtime behavior require deployment-time verification.
