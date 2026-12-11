# SEX-CHAT V18.4 – Mobile QR Scanner & Per-Announcement Button Destinations

This patch is based on V18.3 and is intentionally limited to:
- `package.json`
- `server.js`
- `public/index.html`
- `public/admin.html`
- this release note

## 1. Mobile in-app QR scanner

The Security Center now has two separate actions:
- **Generate Sign-in QR Code** – use on the computer that needs to sign in.
- **Scan Computer QR Code** – use on the phone that is already signed in.

On the phone, open Security Center → Scan Computer QR Code, allow camera access, and point the rear camera at the QR code shown on the computer. The phone validates that the QR URL uses HTTPS and the expected `/qr-login.html` path, then submits the one-time token to the authenticated approval endpoint. The computer completes sign-in through the existing 90-second, one-time challenge flow.

Camera access requires HTTPS and browser camera permission. The scanner uses `html5-qrcode` and is served locally from the installed npm package at `/vendor/html5-qrcode/`; it does not rely on a third-party runtime CDN. Railway installs the new dependency from `package.json` during deployment.

## 2. Announcement button destination per announcement

The admin announcement form now has a **Button destination** selector. It can fill a distinct deep link for each announcement:
- Wallet / Deposit: `/?open=wallet`
- Promotions: `/?open=promotions`
- Adult Chat Promotion: `/?open=special-1`
- Welcome Rewards: `/?open=special-2`
- Gold Membership: `/?open=special-3`
- Special Events: `/?open=special-4`
- VIP Membership: `/?open=vip`
- Gift Cards: `/?open=gift-cards`
- Home: `/?open=home`

Choose **Custom URL** to enter any other HTTPS URL or safe site-relative path. Each announcement continues to save its own `button_label` and `button_url` in the existing `frontend_announcements` row; no database migration is required. Editing an announcement loads its previously saved destination into the selector when it matches a supported internal page.

## Deployment

1. Back up the current V18.3 project and PostgreSQL database.
2. Replace the project files with this V18.4 package and push to GitHub.
3. Deploy through Railway. Railway must run `npm install` (or its normal package install step) so `html5-qrcode` is installed.
4. Open the site over HTTPS. On the computer, generate the QR code. On the signed-in phone, open Security Center and select **Scan Computer QR Code**.
5. In Admin → Frontend Announcements, choose a destination separately for each announcement before publishing.

No database tables or existing records are deleted or reset by this patch.
