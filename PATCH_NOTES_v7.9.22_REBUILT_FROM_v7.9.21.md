# X-Wallet v7.9.22 — rebuilt from v7.9.21 backup

Base: `XWALLET_v7.9.21_CURRENT_TELEGRAM_ACCOUNTS_ONLY(2).zip`

## Scope-limited changes
- Replaced the message-reaction picker glyphs with inline professional SVG icons. The selected reaction is still translated to Telegram's native reaction value and sent through the existing Telegram reaction API, so Telegram synchronization remains server-side.
- Added administrator quota fields: Telegram personal accounts (5/10/15/20/30/50), employee accounts (5/20/50), and administrator accounts (1/5/unlimited).
- Enforced administrator quotas on server-side employee/admin creation and Telegram account authorization; UI limits alone are not trusted.
- Added `created_by_user_id` ownership to Telegram account records so each administrator's connected-account quota can be counted independently.
- Added additive, idempotent PostgreSQL/SQLite column migration. Existing users, Telegram sessions, messages, assignments, and other records are not deleted or rewritten. On first migration, pre-existing administrator accounts receive the minimum quotas (5 Telegram accounts, 5 employee accounts, 1 administrator account) so their existing permitted workflows are not abruptly locked.

## Files changed
- `app/main.py`
- `app/models.py`
- `app/telegram_service.py`
- `static/index.html`
- `PATCH_NOTES_v7.9.22_REBUILT_FROM_v7.9.21.md`

## Validation
- Python syntax compilation: passed.
- Inline JavaScript syntax check (`node --check`): passed.
- Full pytest collection could not run in this environment because runtime dependencies including `python-jose` and `telethon` are not installed.
- No live Railway/PostgreSQL/Telegram integration test was performed. Deploy first to a staging environment or after a fresh database backup, then verify account quotas and reaction sync with a Telegram account that has reaction permission.
