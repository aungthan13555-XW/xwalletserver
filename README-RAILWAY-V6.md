# SEX-CHAT V6 — Railway deployment package

## Included
- Node.js + Express server that Railway can start with `npm start`.
- Chaturbate Users Online API server-side proxy; the affiliate URL is never exposed through client-side JavaScript.
- Admin page controls to save and test the Chaturbate endpoint.
- Public page loads live-room cards from `/api/providers/chaturbate/rooms` and provides a direct link to the broadcaster's official Chaturbate room.
- Existing registration/IP logging, admin user list, crypto address/QR configuration UI and Socket.IO chat scaffolding are retained from the prior prototype.

## Important limitations before production
1. Chaturbate's Users Online v2 documentation page is account-gated. The endpoint response could not be verified from this build environment. The adapter supports common response envelopes (`rooms`, `results`, `data`, `models`) and common room fields, but if your actual JSON uses a different schema, adjust `findRooms()` / `normalizeRoom()` in `server.js` after testing.
2. The public room button opens the official Chaturbate room in a new tab. It does not scrape, proxy, download, record, or rebroadcast streams. Do not replace it with an iframe unless your Chaturbate account's current official embed instructions explicitly authorize the exact embed format and affiliate tracking parameters.
3. This build does not implement paid viewing, wallet crediting, blockchain deposit verification, user authentication sessions, OAuth, or production-grade age/identity verification. The previous demo deposit flow is intentionally disabled (HTTP 501) so users cannot be misled into sending funds to an unverified payment flow.
4. A client-side 18+ checkbox is not legally sufficient age verification. Before making adult content accessible, deploy an age-assurance method appropriate to every target jurisdiction, confirm all performers are adults and have provided documented consent, and implement privacy, moderation, takedown, recordkeeping and payment-provider compliance processes.
5. Chaturbate API and affiliate program terms, rate limits, country restrictions, and commercial-use rights control. Do not exceed the permitted request rate. Automatic polling is disabled by default.
6. JSON files on the container filesystem may be lost on redeploy/restart. Add a Railway Volume mounted at `/app/data` for persistence, or migrate records/configuration to a managed database before production.

## Railway deployment
Railway's standard project deployment workflow is via a GitHub repository or Railway CLI; the dashboard does not deploy a raw ZIP file as a project. Extract this ZIP first.

### Option A — GitHub (dashboard)
1. Extract the ZIP on your computer.
2. Create a new **private** GitHub repository, for example `sex-chat-railway-v6`.
3. Upload the extracted files and folders to the repository root (make sure `package.json` and `server.js` are at the root, not inside another nested folder).
4. In Railway, choose **New Project → Deploy from GitHub repo**, select that repository.
5. In the Railway service, open **Variables** and add:
   - `ADMIN_API_TOKEN` = a long random secret (at least 32 characters; do not share it)
   - `CHATURBATE_API_URL` = `https://chaturbate.com/api/public/affiliates/onlinerooms/?wm=KU6NF&client_ip=request_ip`
   - `DATA_DIR` = `/app/data`
   - `TRUST_PROXY` = `true`
6. Do not set `CHATURBATE_POLL_MS` until you have confirmed the API's allowed refresh interval. For initial use, leave it unset; the server fetches once at startup and the admin can refresh manually.
7. Click **Deploy**. When deployment succeeds, open **Settings → Networking → Generate Domain**.
8. Visit `/health` on the generated domain. It should return `{"ok":true,"service":"SEX-CHAT","version":"6.0.0"}`.
9. Visit `/admin.html`, choose **Live API / WebSocket**, click **Test Chaturbate API / Refresh live rooms**, and enter the `ADMIN_API_TOKEN` value when prompted.
10. Open the main domain. Live room cards should appear if the API request succeeds and the response contains a supported rooms array.

### Option B — Railway CLI
Install Railway CLI, open a terminal in the extracted project folder, run `railway login`, `railway init`, then `railway up`. Add the same Variables in the Railway dashboard and generate a public domain.

## Chaturbate API settings
Default endpoint:
`https://chaturbate.com/api/public/affiliates/onlinerooms/?wm=KU6NF&client_ip=request_ip`

`wm=KU6NF` is the affiliate marker provided by the site owner. `client_ip=request_ip` is preserved exactly as supplied in the Users Online API instructions. Do not replace it with a guessed IP value. If Chaturbate's account-specific documentation says the placeholder must be substituted in server-side calls, implement that exactly as documented.

## Admin access
The admin API requires the `x-admin-token` header. The admin page prompts for the value when an admin action is used. Never put `ADMIN_API_TOKEN` into HTML or frontend JavaScript.

## Test endpoints
- `GET /health`
- `GET /api/providers/chaturbate/status`
- `GET /api/providers/chaturbate/rooms`
- `POST /api/admin/providers/chaturbate/test` (requires `x-admin-token`)

## Official references
- Railway quick start: https://docs.railway.com/quick-start
- Chaturbate affiliate promo tools: https://chaturbate.com/affiliates/promotools/
- Chaturbate Users Online API v2: https://chaturbate.com/affiliates/promotools/api_usersonline/
