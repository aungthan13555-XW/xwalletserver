SEX-CHAT V5 update
- Registered Users adds Registration IP. Front-end email registration now calls the backend registration endpoint, which captures req.ip and persists records in data/users.json. Admin user search is protected by ADMIN_API_TOKEN.
- Crypto Addresses has separate address and uploaded PNG/JPG/WEBP QR per network: USDT TRC-20, USDT ERC-20, USDT BEP-20, ETH ERC-20, BNB BEP-20, BTC. Frontend deposit order returns selected address and uploaded QR.
- Frontend Promotions page added.

Install: Node.js 20+, npm install, copy .env.example to .env, set a long ADMIN_API_TOKEN, configure TRUST_PROXY_HOPS only behind a trusted reverse proxy, npm start. Frontend / and admin /admin.html.

Limitations/security:
- Existing historical registration IPs cannot be reconstructed. Google/X/Telegram OAuth callbacks are not implemented; after verifying identity, their server-side callback must call persistRegistration() with IP captured at the original authorization request. Never accept an IP from browser JSON.
- TRUST_PROXY_HOPS must match the actual trusted proxy chain or req.ip may be spoofable.
- Admin prompt token is a prototype gate, not complete MFA/RBAC.
- QR/address settings are persisted in data/payment-config.json on this server; protect server filesystem backups and use encrypted secret storage where appropriate. Use secure persistent storage before production.
- Deposits are not credited automatically; blockchain confirmation/webhook integration is not implemented.
- Watch billing is prototype-only, not production authenticated metering.
- Stripcash Models Database API/Player requires official partner access: https://stripcash.com/ (advertises HLS, VAST and 35+ attributes). BongaCash promo tools: https://bongacash.com/promo (API models and embedded room widget). Credentials and usage rights are subject to provider terms.
- LiveKit Cloud: https://cloud.livekit.io/; self-hosting docs: https://docs.livekit.io/transport/self-hosting/. It is WebRTC infrastructure for your own contracted/consenting creators, not a third-party cam directory.
