# X-WALLET v7.9.13 — Legacy employee presence and pin compatibility

Base: v7.9.12_NEW_RAILWAY_ONLY.

## Scope
- Preserve the migrated users, user IDs, customer assignments, Telegram account bindings, messages, and existing database records.
- Make heartbeat presence use the signed-in JWT session ID as the authoritative key, avoiding stale/missing browser `X-Session-Key` values writing heartbeat to a different session row. The same key resolution is used for presence channel and logout updates.
- Add an additive schema compatibility check for `customer_user_states` so missing pin/archive/manual-unread/timestamp columns are added without dropping or recreating existing data.
- Make creation of an employee/customer workspace-state row resilient to concurrent first-time pin/state updates.
- Attach the right-click customer menu handler directly to inbox customer rows while retaining the delegated handler.
- Keep the new Railway base URL from the prior URL-only package.

## Files changed in this patch
- `app/main.py`
- `static/index.html`
- This patch note.

No employee accounts, passwords, assignments, Telegram account bindings, customer rows, messages, or database contents are reset or re-imported.

## Validation
- Python compile check: passed.
- Browser inline JavaScript syntax check (`node --check`): passed.
- ZIP integrity check: performed on the final archive.
- Automated pytest suite: not completed in this environment because runtime dependencies (`python-jose`, `telethon`) are not installed.
- Railway/PostgreSQL integration and real employee login tests: not performed here; these require deployment and the user's live Railway database.
