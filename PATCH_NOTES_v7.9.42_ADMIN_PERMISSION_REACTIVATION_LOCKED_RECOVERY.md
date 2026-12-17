# X-WALLET v7.9.42 — Administrator Permission Reactivation & Locked Recovery

## Scoped changes
- A Super Admin saving an administrator's permissions now restores that administrator's login status in the same database transaction and clears the expired lock.
- If the administrator's previous expiry is already in the past and the Super Admin saves permissions without selecting a new validity, the account receives a one-month renewal so it cannot immediately re-lock.
- Selecting a new validity or exact expiry continues to use the existing expiry calculation and validation.
- Added a minimal public account-status endpoint used only by the administrator recovery screen. It exposes no user ID, permissions, or plan details; it reports whether the administrator can log in and the configured Super Admin contact URL.
- When an administrator expires or is disabled, the login UI shows a non-dismissible recovery modal. It polls the account status and automatically closes and retries login after the Super Admin restores the account.

## Files changed
- `app/main.py`
- `static/index.html`
- This patch note

No database schema, Telegram, chat, attendance, assignment, media, or other application feature code was changed.
