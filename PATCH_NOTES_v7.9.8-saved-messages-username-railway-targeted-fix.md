# X-WALLET v7.9.8 — targeted Saved Messages username visibility and favicon fix

## Changes in this patch only
1. Employee-visible Saved Messages now retain Telegram `@usernames` and `t.me` text so the frontend's existing Telegram-link renderer can make them clickable.
2. Phone numbers remain redacted in Saved Messages for employee accounts.
3. Ordinary customer conversations keep the existing username and phone-number redaction behavior.
4. Added `/favicon.ico` and `static/favicon.ico` to remove the harmless favicon 404 shown in Railway Network Logs.

## Railway log analysis from the supplied screenshots
- `GET /favicon.ico -> 404`: confirmed missing favicon asset; fixed in this patch.
- `POST /api/presence/heartbeat -> 499`, `GET /api/notifications -> 499`, `GET /api/inbox -> 499`: HTTP 499 means the requesting client/proxy closed the request before the application completed it. The screenshots do not show an application exception, database error, or 5xx response for these requests. These entries alone do not prove a backend failure and cannot safely be “fixed” by changing server logic. They can occur during page reload/navigation, tab closure, or client-side request cancellation.
- The same screenshot also shows successful 200 responses for `/api/me`, `/api/inbox`, `/api/notifications`, and heartbeat around the same time. This indicates the service was responding successfully for other requests during the captured window.
- No evidence in these screenshots supports changing PostgreSQL, Railway Volume, environment variables, or Telegram session storage; those were intentionally left untouched.

## Validation
- Python source compilation: passed.
- Frontend JavaScript syntax check (`node --check`): passed.
- Targeted redaction behavior check: Saved Messages retains `@username` and `t.me` while phone number remains hidden; ordinary employee chat retains existing username redaction.
- ZIP integrity: passed.
- Not performed: live Railway deployment test, employee browser click test, or production API load test.

## Scope
No Telegram login flow, account assignment, customer access rules, database schema, Railway storage, or other CRM features were changed.
