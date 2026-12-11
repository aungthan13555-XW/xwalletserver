# SEX-CHAT V7 – Persistent Sessions

## Changes
- Member login and registration sessions now use a persistent HttpOnly cookie and a 100-year server-side expiry, refreshed on authenticated requests. This removes the previous 7-day forced expiry. Sessions are still revoked when the user logs out or an administrator disables/revokes the account.
- Admin API Token is exchanged once for a persistent HttpOnly `sc_admin_session` cookie. Admin pages use the shared cookie for all protected actions; the raw token is not stored in localStorage/sessionStorage or embedded in page source.
- Admin sessions can be ended with the `Log out administrator session` button.
- Existing unexpired member sessions are extended during database initialization.

## Deploy
Replace the project files with this ZIP and deploy through the existing Railway service. Keep the existing `DATABASE_URL` and `ADMIN_API_TOKEN`. The application creates the `admin_sessions` table automatically. No PostgreSQL reset or data deletion is required.

## Notes
“Persistent until logout/revocation” is the intended behavior. Browsers can still remove cookies if the user clears site data, uses private browsing, or browser/device policy removes cookies. The server can revoke sessions independently.
