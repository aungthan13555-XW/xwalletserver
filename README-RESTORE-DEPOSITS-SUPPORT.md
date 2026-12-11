# SEX-CHAT V7 — Deposit Networks, Persistent Login & Support Contact

This patch is based on the previously supplied `SEX-CHAT-RAILWAY-V7-PERSISTENT-SESSION-ADMIN-AUTH` project. It preserves the existing PostgreSQL wallet/deposit schema and the previous long-lived member/admin session implementation.

## Changes

- Payment address admin API now reads and returns the enabled state for each network.
- Crypto Addresses page now has an explicit `Enable this payment network` checkbox for each network.
- Saving an address/QR also saves the enabled state in the same `payment_methods` table used by the member deposit form.
- On startup, previously saved non-empty payment addresses that were still disabled are automatically enabled once, restoring configured networks such as USDT-TRC20. Empty addresses remain disabled.
- Member deposit network API returns only enabled networks with non-empty addresses.
- Added persistent `support_contact` settings table and public/admin APIs.
- Added Admin → Customer Support settings for Telegram, WhatsApp, phone, email, or HTTPS website contact.
- Member page loads the configured contact and provides a working contact link from the bottom-right support button.
- Member page now shows My account / Log out after a successful session restore, instead of continuing to show Log in / Register.
- Registration and login wait for `/api/me` to confirm the new session before closing the modal.
- Existing member sessions in PostgreSQL are extended to 100 years during startup; browser cookie remains a persistent cookie with the browser's supported Max-Age cap.

## Deploy

1. Replace the project files with this ZIP's project directory, or copy the changed files into the same project:
   - `server.js`
   - `public/index.html`
   - `public/admin.html`
2. Commit and push to GitHub so Railway redeploys.
3. Do not delete or recreate PostgreSQL. Do not change `DATABASE_URL` or `ADMIN_API_TOKEN`.
4. Open Admin → Crypto Addresses. Check the Enable box for each configured network (USDT-TRC20 should be checked automatically if its address was already saved), then save.
5. Open Admin → Customer Support, choose a contact type, enter the official support handle/number/address, enable it, and save.
6. Refresh the member page with Ctrl+F5. Open Wallet to verify available networks and the support button to verify the contact link.

## Notes

- A payment network is displayed to members only when it is enabled and has a non-empty address.
- The system does not invent a wallet address. If USDT-TRC20 still has no address in PostgreSQL, enter the correct USDT TRC-20 receiving address in Admin → Crypto Addresses before enabling it.
- Persistent login does not survive explicit logout, browser data deletion, account suspension, or server-side session revocation.
- Customer support links are generated only for the selected supported type. Custom website links must use HTTPS.

## Validation performed

- `node --check server.js`
- Inline JavaScript syntax check for `public/index.html`
- Inline JavaScript syntax check for `public/admin.html`
- ZIP integrity check

Railway production database/API behavior still requires deployment verification.
