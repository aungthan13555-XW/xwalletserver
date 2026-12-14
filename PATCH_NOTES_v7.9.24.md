# X-WALLET targeted patch

Base archive: XWALLET_v7.9.23_REMOVE_REACTIONS_SUPERADMIN_ONLY_QUOTAS.zip

Changes requested:
1. Removed the Social Channels navigation entry and its page from the Super Admin workspace. Removed the now-unused channel layout CSS.
2. Added the `subsuperadmin` delegated role, displayed in the UI as `X-WALLET SUPERADMIN`.
3. Added X-WALLET SUPERADMIN as a role option in Create Employee / Administrator. Only the root Super Admin can create this role.
4. Added an X-WALLET SUPERADMIN section label and creation guidance in Create Team / Team Management.
5. Sub-superadmin accounts receive an admin-style workspace, with permissions selected at creation. The Telegram offline-alert and attendance-management settings are shown only when the matching `alerts.manage` / `attendance.manage` permission is granted. Their configuration endpoints now enforce those permissions.
6. Sub-superadmins are not treated as root superadmins: they do not bypass the permission matrix, cannot create another sub-superadmin, and do not see quota controls. They inherit bounded operating limits (50 Telegram accounts, 50 employee accounts, 1 child administrator) for backend quota enforcement.
7. Root Super Admin can edit delegated permission sets for both Administrator and X-WALLET SUPERADMIN accounts.

Files changed:
- app/main.py
- static/index.html

Validation:
- Python compile checks passed for app/main.py, app/telegram_service.py, app/models.py.
- Inline JavaScript syntax check passed.
- Removed Social Channels page and navigation references.
- ZIP integrity check passed.
- No Railway deployment, database, or Telegram live integration test was performed.
