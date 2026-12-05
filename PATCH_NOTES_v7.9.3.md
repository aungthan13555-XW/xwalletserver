# X-WALLET v7.9.3 — Restore Telegram binding from v7.8.4 + instant conversation cache

## Scope
This release changes only the Telegram personal-account binding flow and the Chatting conversation display/cache behavior, based on the two user-provided source archives.

## Telegram binding restoration
- Restored `begin_login()` and `finish_login()` from the supplied v7.8.4 source.
- Restored the v7.8.4 `POST /api/admin/telegram/begin` response contract (`phone_code_hash`).
- Restored the v7.8.4 browser handlers for begin/complete Telegram authorization.
- Pinned Telethon back to `1.40.0`, matching the supplied v7.8.4 working dependency set.
- Kept the v7.9.2 account ownership, audit, employee, Online Service, and other unrelated features.
- The restored flow uses Telethon's real `send_code_request(phone)` and `sign_in(...)`. It does not fabricate a code or delivery receipt.

## Chatting conversation display
- Added IndexedDB cache keyed by logged-in user ID + customer ID, with an in-memory hot cache.
- First visit still fetches persisted PostgreSQL messages and waits for first history import if needed.
- Later clicks render cached messages immediately; they do not clear the conversation pane or issue a full message-list request.
- Existing inbox refresh detects newer message IDs and updates the browser cache in the background.
- Sending text or attachments refreshes the current conversation once and updates the cache.
- PostgreSQL remains the authoritative persistent store; browser cache keeps the last 500 messages per customer for immediate display.

## Validation
- Python source compilation passed.
- JavaScript syntax check is performed separately during packaging.
- Live Telegram delivery and Railway behavior cannot be certified from a local source archive; deploy and test with an account you control.
