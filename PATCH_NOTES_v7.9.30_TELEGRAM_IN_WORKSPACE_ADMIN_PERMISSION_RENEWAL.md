# X-WALLET v7.9.30 — Telegram in-workspace links + administrator permission renewal

Based on v7.9.29. Scope limited to `app/main.py` and `static/index.html`.

## Changes
- Telegram username / t.me links in chat messages now resolve through the currently selected linked Telegram account and open as CRM conversations inside the chat workbench, rather than opening an external browser tab.
- Customer message payloads now include the linked Telegram account ID for in-workspace username resolution across regular chats as well as Saved Messages.
- Existing `/api/telegram/open-user` resolves the username with the connected Telegram client, creates/updates the CRM customer, queues history synchronization, and lets the operator send messages through the connected Telegram account.
- Super Admin's existing administrator permission editor now also edits the administrator plan tier (STARTER / PROFESSIONAL / ENTERPRISE) and login validity (10 seconds for testing, 1 day, 7 days, 1 / 3 / 6 months, 1 year, or a specific date/time).
- Updating an administrator's plan/expiry does not silently reactivate a disabled or expired account. The explicit Restore Account action remains required. When restoring, a newly configured future expiry date is preserved.
- Expiry modal now displays only one Return to login action, retaining the existing professional modal styling.

## Files changed
- `app/main.py`
- `static/index.html`

No other application files were intentionally modified. No database tables or customer/chat records were deleted. Existing v7.9.29 database columns are reused.

## Checks
- Python compile check: passed.
- JavaScript syntax check (`node --check`): passed.
- ZIP integrity check: passed.
- Live Railway Telegram account sync and PostgreSQL integration: not tested in this environment; verify with a test Telegram account before production rollout.
