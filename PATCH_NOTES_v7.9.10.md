# X-WALLET v7.9.10 targeted employee login, session, and media cache patch

## Scope
Based on the supplied `XWALLET_v7.9.9_employee_bound_account_switch_patch(1).zip`.
Only these application files are modified:
- `app/main.py`
- `static/index.html`

All other application files, configuration, Telegram account/session data, database models, teams, assignments, customer records, and message records are retained unchanged.

## Fixes
- Login now returns a clear English disabled-account message: `Your account is currently disabled. Please contact your administrator.`
- Incorrect credentials now report a password/username error separately. Reactivating an account does not silently change its password; if the password itself is wrong, an administrator must use the existing Reset Password control.
- Successful normal and 2FA logins lock the user row while replacing active sessions, preventing concurrent logins from leaving two active sessions for one account on PostgreSQL.
- The previous device checks its session every 5 seconds. When another device signs in, the old session is invalidated and a centered modal displays: `Your account is now signed in on another device. This session has been signed out.`
- Existing explicit Logout behavior is retained. The long-lived token and local browser persistence behavior are retained.
- Message media blobs are now cached in IndexedDB (version 2) and reused after page refreshes and subsequent logins in the same browser profile. The server/PostgreSQL remains authoritative; this browser cache does not replace Railway persistent media storage.
- Existing employee right-click Archive/Unarchive, Pin/Unpin, and Mark as Unread actions and per-user state API were already present in the supplied archive; they remain intact and are not restricted to Super Admin in the code.

## Validation
- Python syntax compilation: passed for `app/main.py`, `app/models.py`, and `app/security.py`.
- Inline JavaScript syntax check (`node --check`): passed.
- Existing pytest suite: not completed. Test collection is blocked because this execution environment lacks runtime dependencies `python-jose` and `telethon`.
- No live Railway/database/browser integration test was possible here.

## Deployment
Deploy the complete ZIP as the Railway application source. Do not run SQL migrations or restore database backups for this patch. Keep the existing Railway PostgreSQL database and attached volume.
