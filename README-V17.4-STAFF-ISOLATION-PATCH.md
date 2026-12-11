# V17.4 targeted security and room UI patch

This patch is based on the uploaded V17.4 project. It does not replace the PostgreSQL database or change existing Railway secrets.

## Changes
- Split primary administrator and staff browser sessions into separate HttpOnly cookies (`sc_admin_session` and `sc_staff_session`).
- Require an explicit staff-context header for staff sessions on shared administrator APIs; primary-admin pages no longer accept staff sessions.
- Each employee login link is bound to that staff account ID; the login API rejects mismatched accounts. Staff login routes Deposit Review staff to a dedicated `staff.html` workspace. Custom-permission staff administrators use the admin workspace in staff context, which is hidden until server-side session validation finishes.
- Primary administrator and staff use separate HttpOnly cookies and explicit request contexts. Signing into one role clears the opposite role cookie in that same browser profile so the profile cannot mix roles; sessions on other devices remain separate. Use separate browser profiles/devices for simultaneous superadmin and staff work.
- Removed the default `superadmin` username from the primary-admin login form and changed staff login autofill field names/autocomplete behavior.
- Added a standalone Deposit Review staff page with order filters, review actions, auto-refresh, theme/language controls, notification count, and optional spoken new-order alert.
- Added server-validated anonymous room messages for members with active Invisible Mode. Anonymous message reads hide the account name and member ID from other room participants.
- Sanitized creator display labels to remove external URLs and changed live-room provider labels to `SEX-CHAT 公共直播间`.
- Replaced the browser-native “Choose a wallet first” alert with the existing centered SEX-CHAT modal.

## Deployment
1. Deploy this project ZIP to the same Railway service and keep the existing PostgreSQL database attached.
2. Keep the existing Railway Variables. No new secret is required for this patch.
3. The existing startup database initialization adds `room_chat_messages.is_anonymous` automatically; do not delete or recreate the database.
4. After deployment, test a Deposit Review staff login in a separate browser profile from the superadmin login. Confirm staff is sent to `/staff.html` and can only read/review deposits.
5. Test superadmin login separately at `/admin.html`; confirm the staff session cannot enter the superadmin workspace.
6. Test anonymous chat with an account whose Invisible Mode is active. The server rejects anonymous submissions after Invisible Mode expires.

## Important
- Browser cookies are isolated by role. For simultaneous use by different people, use separate browser profiles/devices; signing into one role in the same profile ends the other role's browser cookie.
- The patch has been syntax-checked. Live Railway/PostgreSQL behavior still needs verification after deployment because this offline workspace cannot access your Railway database.
