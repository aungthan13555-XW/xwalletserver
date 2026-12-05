# X-WALLET v7.8.6 — Telegram history, login-code visibility, DB width and avatar retry fixes

- Added additive PostgreSQL migration widening dynamic `telegram_accounts.label`, `customers.alias`, `messages.sender_label`, and `presence_sessions.session_key` from VARCHAR(120) to TEXT. Existing records and Telegram Sessions are preserved.
- Selecting a customer with no imported messages now queues per-customer Telegram history import; the chat UI polls for the result and displays sync errors instead of remaining indefinitely on a blank/loading panel.
- Telegram login initiation now returns the actual Telethon delivery type and human-readable instructions (Telegram in-app, SMS, call, or email where supported). Added an optional Telegram SMS fallback request; availability is controlled by Telegram.
- Avatar sync now uses lower concurrency, a longer bounded timeout and one retry for transient network failures.
- Existing Online Service owner selection is retained; after successful login the new Telegram account is assigned to the selected employee as before. Existing connected account can still be bound through the account owner selector.

## Deployment

Deploy the complete project. Keep the existing PostgreSQL database, Railway volume, `SESSION_ENCRYPTION_KEY`, `JWT_SECRET`, `TELEGRAM_API_ID`, and `TELEGRAM_API_HASH`. Do not delete or regenerate Telegram Sessions.

## Validation

Static syntax checks and archive integrity checks are required before release. Live Telegram delivery and Railway PostgreSQL migration must still be verified on the deployed service.
