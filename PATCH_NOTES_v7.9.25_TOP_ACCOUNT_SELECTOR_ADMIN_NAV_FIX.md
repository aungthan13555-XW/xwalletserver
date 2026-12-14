# X-WALLET v7.9.25 targeted repair

Base: XWALLET_v7.9.24_BACKUP_BASE_PRO_UPGRADE_CONTACT.zip

Requested fixes:
1. Restored a top-right Telegram account selector for Super Admin and Administrator accounts. It loads active Telegram accounts from the existing admin Telegram accounts API. Selecting an account filters the chat workbench by that Telegram account. For Super Admin, an employee must first be selected so the selector only narrows that employee's bound accounts.
2. Fixed the admin navigation click failure. The Social Channels page had been removed, but the shared show() navigation handler still attempted to access the removed `channels` element. It now toggles only existing pages and safely checks elements before changing their classes.
3. Added server-side account_id filtering for administrator inbox requests, including validation that a selected account belongs to the selected employee for employee-scoped views.

Files changed in this repair:
- static/index.html
- app/main.py

Validation:
- Python compilation passed for app/main.py and app/models.py.
- Inline JavaScript syntax check passed.
- ZIP integrity check passed.

Not performed:
- No live Railway deployment or production database test.
