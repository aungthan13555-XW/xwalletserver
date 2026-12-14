# X-WALLET v7.9.22 — rebuilt from v7.9.21 backup

Base: `XWALLET_v7.9.21_CURRENT_TELEGRAM_ACCOUNTS_ONLY(3).zip`

## Scoped changes
- Replaced the chat message reaction picker with inline SVG icons (no emoji glyphs are rendered in the picker). The selected reaction is translated to Telegram's supported Unicode reaction value for the Telegram API; Telegram itself does not accept SVG reaction payloads.
- Fixed administrator navigation so delegated administrators can open the Admin Dashboard when their permissions allow it.
- Added delegated-admin quotas: Telegram personal accounts (5/10/15/20/30/50), employee accounts (5/20/50), and child administrator accounts (1/5/unlimited).
- Enforced quotas in backend routes, stored the creator of each newly connected Telegram account, and exposed account usage counts in the admin user list.
- Added backward-compatible additive columns; existing user, customer, message, assignment, and Telegram session records are not deleted or rewritten.

## Validation
- Python bytecode compilation: passed.
- Inline JavaScript syntax check with Node.js: passed.
- ZIP integrity: checked after packaging.
- Full pytest collection could not run in this environment because `python-jose` and `telethon` are not installed. Railway/Telegram live integration has not been tested here.
