# X-WALLET v7.9.16 — Employee Saved Messages visibility and send fix

Base: `XWALLET_v7.9.15_MEDIA_GALLERY_CACHE_FIX.zip`

## Requested scope
Repair only employee Telegram Saved Messages visibility, history loading access, and sending.

## Changes
- `app/main.py`: employees can access the Saved Messages dialog only when its Telegram account is explicitly assigned to that employee and is not deleted. Ordinary customers still require an active customer-level assignment.
- `app/telegram_service.py`: Saved Messages media sending now targets the authenticated Telegram account's self-chat, matching the existing text-send behavior.
- Existing multi-account Saved Messages inbox grouping and history loading are preserved.

## Unchanged
- PostgreSQL schema and data; no SQL migration or restore.
- Customer assignment/revocation behavior.
- Ordinary customer visibility and chat access rules.
- Frontend layout and other features.

## Validation
- Python syntax compilation: performed during packaging.
- ZIP integrity: performed during packaging.
- Live Railway/Telegram send and multi-account verification: not performed in this environment.
