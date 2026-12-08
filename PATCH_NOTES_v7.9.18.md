# X-WALLET v7.9.18 — Employee IP page-access enforcement

Base: XWALLET v7.9.17_EMPLOYEE_ACCOUNT_FILTER_RELINK_UNREAD_CACHE_FIX.zip

## Changes
- Resolve visitor IP from Railway forwarded client-IP headers (validated as an IP address), with the socket peer as fallback.
- Apply employee IP block rules to the generic `/` page before returning HTML.
- Enforce the employee-specific allow/block policy before serving `/login/{username}`, `/finding/{username}`, and `/online-service/{username}`.
- Enforce the same employee policy immediately after resolving the username on `/api/auth/login`, before password verification or issuing a 2FA challenge.
- Keep the existing second-stage 2FA IP check.
- Dedicated administrator/super-administrator login routes remain outside employee-specific IP policy.

## Files changed
- `app/main.py`
- `PATCH_NOTES_v7.9.18.md`

No database schema, customer data, Telegram sessions, or other application files were changed.

## Validation
- Python AST/syntax parse: PASS.
- Archive integrity: PASS.
- Live Railway proxy-header behavior and browser access-denial test: NOT performed here. Deploy and verify from the blacklisted public IP and an approved IP before relying on this control.
