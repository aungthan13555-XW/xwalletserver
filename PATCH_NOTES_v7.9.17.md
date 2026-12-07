# X-WALLET v7.9.17 — Employee account selector, admin assignment selector, reconnect, and read-state refresh

Base archive: `XWALLET_v7.9.16_SAVED_MESSAGES_EMPLOYEE_SYNC_SEND_FIX(2).zip`

## Requested changes
1. Employee Chat Workspace account selector now includes **全部账号**. Selecting it shows all customers assigned to the employee across all Telegram accounts already bound to that employee. Choosing one account continues to narrow the inbox.
2. In the administrator Telegram customer assignment rows, selecting an employee now reveals a second selector containing that employee's already-bound Telegram account(s), restricted to the selected customer's owning account. The assignment is rejected in the UI unless the selected employee-bound account matches the customer's account.
3. Bulk assignment has the same employee-bound account selector and validation.
4. Telegram account cards now show **重新连接** immediately before **取消连接**. Reconnect reuses the encrypted saved Telegram session and does not create a duplicate Telegram account or request a new login code. If the saved session has been revoked/expired, the endpoint returns an error and normal reauthorization is required.
5. After a conversation is opened and the server confirms it as read, the inbox is refreshed immediately so the red unread indicator is updated without waiting for the next polling cycle.
6. Existing IndexedDB chat-history and media-blob caching is retained. It was already present in the supplied v7.9.16 source; it was not replaced or weakened.

## Files changed
- `app/main.py` — added one authenticated reconnect endpoint.
- `static/index.html` — added the employee account selector behavior, assignment account selectors, reconnect control, and immediate inbox refresh after read.
- `PATCH_NOTES_v7.9.17.md` — this release note.

## Preserved
- `app/telegram_service.py` and all other source files unchanged.
- No database schema changes, SQL migration, data deletion, or database restore.
- Existing assignment/revocation backend logic and other workspace features unchanged.

## Validation
- Python syntax compilation: PASS.
- Inline JavaScript syntax check with Node: PASS.
- ZIP integrity check: PASS.
- Live Railway, Telegram reconnect, and multi-employee end-to-end tests: NOT performed in this packaging environment.
