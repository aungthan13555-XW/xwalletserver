# X-WALLET v7.9.8 — Employee Account Selector & IP Security

## Changes
- Employee-to-Telegram lookup now offers only active employees that have at least one non-deleted Telegram account assigned.
- Lookup compares the internal employee database ID to `telegram_accounts.assigned_user_id`; public User IDs are display-only.
- Selecting an employee chooses their first non-deleted linked Telegram account and loads its customers.
- Added employee IP allowlist/blocklist management for Super Admin only in Accounts & Statistics.
- IP rules apply only to employee roles (`employee`, `chatting`, `finding`, `online_service`); admin and superadmin accounts are unaffected.
- If an employee has one or more allow rules, only listed IPs may log in. Block rules always deny the matching IP. With no allow rules, the account remains unrestricted except for explicit block rules.
- IP policy is checked on password login and again during 2FA verification.
- New `employee_ip_rules` table is created additively by SQLAlchemy metadata; no existing tables or rows are altered.

## Validation
- Python syntax compilation: passed.
- Inline JavaScript syntax (`node --check`): passed.
- Existing pytest suite could not be collected in this environment because project dependencies are not installed (`python-jose`, `telethon`). No claim of full integration test success.
- Railway/proxy IP behavior and live login enforcement still require deployment verification.
