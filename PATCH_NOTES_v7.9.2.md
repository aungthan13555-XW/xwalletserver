# X-WALLET v7.9.2 — Durable Telegram authorization and one-time history import

## Telegram login
- Persist login challenges in PostgreSQL with encrypted phone and Telethon StringSession; challenge survives Railway restarts and multiple web workers.
- Reconnect using the stored encrypted StringSession and the exact phone_code_hash returned by Telegram.
- Reject non-app delivery types because this deployment is configured for Telegram in-app service notifications only; no SMS fallback is invoked.
- UI explicitly distinguishes Telegram RPC acceptance from message delivery (Telegram does not expose a delivery receipt for auth.sendCode).
- Telethon pinned to 1.45.0.

## Chat history
- Added durable per-customer history sync state in PostgreSQL.
- First customer open starts one complete history import; unique message constraint prevents duplicates.
- Successful import is marked completed and future opens read only persisted PostgreSQL messages.
- Existing customers with stored messages are migrated to completed to prevent unnecessary re-imports.
- Interrupted queued/running imports are reset to pending on service startup and resume on next customer open.
- Removed automatic retry query parameter from the inbox open flow and stop polling as soon as completed.

## Safety
- No existing Telegram account sessions, customers, messages, assignments, users, or attendance rows are deleted.
- Keep DATABASE_URL, SESSION_ENCRYPTION_KEY, TELEGRAM_API_ID and TELEGRAM_API_HASH unchanged.
- Actual code delivery remains controlled by Telegram; SentCodeTypeApp means Telegram selected the in-app route, not that a delivery receipt was received.
