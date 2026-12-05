# X-WALLET v7.9.8 targeted avatar and read-receipt repair

Only these existing application files were modified:
- `app/main.py` — employee/admin customer avatar endpoint now serves the persistent cached file or lazily recovers and persists it from the owning connected Telegram account.
- `app/telegram_service.py` — missing/deleted avatar files are eligible for resync; Telegram dialog read watermark is read from the raw dialog object (`item.dialog.read_outbox_max_id`) with compatibility fallback.
- `static/index.html` — inbox avatar hydration reapplies cached object URLs after inbox DOM rerenders, preventing avatars from reverting to placeholders. Admin avatar loading no longer skips customers whose DB avatar path is stale.

No database schema, credentials, account sessions, assignments, messages, or unrelated UI features were intentionally changed.

Validation: Python compileall passed; inline JavaScript `node --check` passed; ZIP integrity passed. Full pytest could not run because the environment is missing the `python-jose` dependency (`ModuleNotFoundError: jose`). Real Telegram photo recovery and read receipt delivery still require Railway deployment and live-account verification.
