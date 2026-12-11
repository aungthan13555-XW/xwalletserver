# SEX-CHAT V7 — Railway deployment

## Included
- PostgreSQL-backed member registration/login and persistent hashed bearer sessions.
- Password hashing with bcrypt, basic registration/login rate limiting, member-owned deposit orders.
- Manual deposit review for USDT TRC-20, USDT ERC-20, USDT BEP-20, ETH ERC-20, BNB BEP-20 and BTC Bitcoin.
- Screenshot upload (PNG/JPEG/WEBP, max 5 MB), TxID uniqueness per network, submit IP and timestamp.
- Atomic approval: row lock + wallet row lock + one ledger entry in one PostgreSQL transaction. Already-reviewed orders cannot be credited again.
- Admin manual credit/debit with required reason, insufficient-balance protection and audit log.
- Telegram order notification to the configured group and personal chat, including screenshot.
- Existing Chaturbate API test endpoint retained; actual provider response/room data remains dependent on affiliate API response and provider terms.

## Railway resources
1. Create a Railway project and deploy this repository.
2. Add a Railway PostgreSQL database plugin. Copy its `DATABASE_URL` reference into the web service Variables (usually `${{Postgres.DATABASE_URL}}`; choose the actual service name Railway shows).
3. Add a Railway Volume mounted at `/app/data` for uploaded screenshots. Set `UPLOAD_DIR=/app/data/uploads`.
4. Add Variables from `.env.example`. Generate your own strong `ADMIN_API_TOKEN`; do not reuse the example.
5. Set `TRUST_PROXY=true` only when the app is behind Railway's trusted proxy.
6. Set Telegram bot token privately in Railway Variables. Add bot to the group and send `/start` to it in the personal chat first.

## Pages
- `/` existing SEX-CHAT discovery frontend
- `/member.html` member registration/login, wallet, deposit submission and order history
- `/finance.html` admin deposit review, network address enable/disable, wallet adjustment and ledger
- `/health` checks service and PostgreSQL connectivity

## Admin usage
Open `/finance.html`, enter `ADMIN_API_TOKEN`, load pending deposits. Verify each TxID independently in the correct official block explorer and compare recipient address, chain, token contract, amount, confirmations and transaction finality before approval. The application intentionally does not claim automatic on-chain verification. Approve/reject actions are immutable status transitions. Manual wallet changes require UID, amount, direction and reason.

## Payment network setup
In `/finance.html`, set the receiving address and enable each network only after checking that the address is controlled by you and belongs to the exact chain. The initial migration leaves all networks disabled. A QR upload interface is not included in this build; provide the address as text until a separately secured QR upload workflow is added. Never reuse an address/QR across incompatible chains.

## Telegram
`TELEGRAM_GROUP_CHAT_ID=-1003329204481`
`TELEGRAM_ADMIN_CHAT_ID=6062973135`
The Telegram Bot API can only message the personal account after the account has started the bot. The bot must be allowed to post in the group. If notification delivery fails, the deposit is still stored and reviewable in the admin page.

## Important limitations before accepting real funds
- This is an application code package, not a guarantee of production readiness. You must deploy PostgreSQL and a persistent Volume, configure valid receiving addresses, create Telegram bot credentials, and verify your legal/payment-provider obligations.
- Member identity is email/password authentication; it is not KYC/age verification. Add the required age/identity checks for your jurisdictions before enabling adult-content access or payments.
- Admin API currently uses one shared `ADMIN_API_TOKEN`; for a public production deployment, add individual admin accounts, MFA, role separation and token rotation.
- Uploaded screenshots are served from the upload directory. Configure private object storage and authenticated image delivery before handling sensitive payment documents at scale.
- Sessions expire after 7 days and are stored in PostgreSQL. Add logout/revocation and email verification before production.
- Manual review means a human verifies the transaction in an independent official block explorer. The app does not automatically verify blockchain transfers or guarantee that a screenshot is genuine.
- Chaturbate live listings depend on the affiliate API's actual response and account eligibility. The API test endpoint must be checked after deployment; this package cannot guarantee live room availability.
- Run staging checks before real-money launch. Do not skip database, authentication, approval/idempotency, backup/restore, upload privacy and Telegram notification checks.


## Admin navigation update
The Admin page now includes a Wallet & Deposits navigation item that embeds the finance console inside the administrator workspace. The finance module remains a separately served component (`/finance.html`) for maintainability, but administrators access it from the main Admin page. Member registration/login is displayed on `/member.html` in the Register / Login panel. Passwords are hashed server-side with bcryptjs; plaintext passwords are not stored.
