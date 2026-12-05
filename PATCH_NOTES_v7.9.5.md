# X-WALLET v7.9.5 — Telegram auth trace + incremental chat loading

## Telegram authorization
- Uses the same Telethon client construction and `send_code_request(phone)` call shape as v7.8.4. Rejects non-app Telegram delivery constructors; no SMS/voice/email fallback is treated as success.
- Keeps the same connected client for `sign_in`; the Railway Dockerfile remains one Uvicorn worker.
- Adds an endpoint trace ID and logs whether the request reached the Telegram endpoint, the RPC response constructor, and selected route. No phone, code, phone_code_hash, API hash, or session is logged.
- Telegram delivery remains controlled by Telegram. `SentCodeTypeApp` is an accepted in-app route, not proof of a visible message or read receipt.

## Chat history and speed
- Historical import no longer downloads every media file serially before saving message text. Text/metadata are persisted first; media is fetched lazily when the user opens that attachment.
- Adds `after` message-ID cursor reads. Cached conversations fetch only new rows instead of reading the latest 500 messages on every click.
- History monitor polls incremental deltas, not the full conversation.
- Cache is rendered before network refresh; network refresh runs in the background. Browser cache holds the latest 500 messages per employee/customer; PostgreSQL remains the full permanent store.
- The 5-second goal is optimized for previously cached conversations and normal database response. First-time Telegram history import and external Telegram network conditions cannot be guaranteed to complete within 5 seconds.

## Validation
- Python/JavaScript syntax and package integrity must pass before deployment.
- Live Telegram delivery must be confirmed using the endpoint trace and a real authorized test account; offline tests cannot prove delivery.
