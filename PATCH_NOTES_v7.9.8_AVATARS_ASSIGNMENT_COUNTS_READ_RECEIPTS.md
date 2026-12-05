# X-WALLET v7.9.8 targeted patch

Only the requested areas were changed:

1. Employee and administrator customer lists now show cached Telegram customer avatars. Avatars in the inbox, chat header, and admin customer list can be clicked to open a centered full-size preview. A permission-checked customer avatar endpoint reuses the existing cached avatar file.
2. Telegram account cards now show total synced customers, distinct customers with an active assignment, and customers without an active assignment. Saved Messages is excluded from assigned/unassigned customer counts.
3. Outgoing messages expose a recipient-read flag. Telethon `UpdateReadHistoryOutbox` updates that flag, and dialog `read_outbox_max_id` reconciles receipts after reconnect/history sync. The chat UI displays a single check for sent/unconfirmed messages and two checks only after Telegram reports the recipient read watermark.

Database change is additive: `messages.read_by_recipient BOOLEAN NOT NULL DEFAULT FALSE`. Existing rows, sessions, customer history, assignments, and other tables are preserved.

Validation performed:
- Python source compilation passed.
- Inline JavaScript syntax check passed with Node.
- Full pytest collection could not run in this environment because runtime dependencies `python-jose` and `telethon` are not installed; no claim of full integration testing is made.
- Telegram delivery/read receipts still require a live Telegram account test after deployment.
