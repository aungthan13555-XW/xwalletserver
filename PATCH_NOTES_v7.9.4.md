# X-WALLET v7.9.4 — Telegram auth diagnostics and non-blocking chat history

## Telegram account connection
- Restores the known-good v7.8.4 Telethon connected-client flow for `auth.sendCode` followed by `signIn`.
- Uses `force_sms=False`; the application does not request an SMS fallback. Telegram still controls the delivery constructor and may return a non-app route.
- Logs a trace ID, masked phone, connection/send stage, Telegram response constructor, and selected route. It never logs the full phone, code, phone_code_hash, API hash, or session string.
- UI reports Telegram RPC acceptance and actual returned route, and explicitly does not claim a delivery receipt.
- A pending login challenge expires after 10 minutes; Railway is configured for one Uvicorn worker so the in-memory pending client remains available between the two HTTP requests.

## Chatting load speed
- Removes the blocking loop that waited for the entire first Telegram history import before completing `openCustomer()`.
- Shows IndexedDB/memory cache first, then already-persisted PostgreSQL messages.
- Starts a background monitor for first-time imports and incrementally refreshes the visible conversation every 2 seconds.
- Subsequent clicks do not wait for Telegram history import. PostgreSQL remains the permanent source of truth; browser cache keeps the latest 500 messages per customer.
- Media previews are hydrated separately from text and limited to the latest 30 media items per render so slow Telegram `GetFileRequest` calls do not delay the conversation text.

## Known limitations / acceptance
- Telegram does not provide an auth-code delivery receipt. `SentCodeTypeApp` proves Telegram selected the in-app service-notification route, not that the recipient opened or saw it. If the code still does not appear, inspect the matching trace ID and confirm the target Telegram account/number, active logged-in sessions, and any Telegram flood/transport errors.
- A complete history with more than 500 messages is still stored in PostgreSQL; the inbox's initial view fetches the latest 500. Older-message pagination is separate.
- Python and JavaScript syntax checks are required after packaging; live Telegram delivery requires a real authorized test account and cannot be simulated offline.
