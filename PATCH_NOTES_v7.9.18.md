# X-WALLET v7.9.18 — IP access, unread state, attendance integration, team branding

Base source: `XWALLET_v7.9.17_EMPLOYEE_ACCOUNT_FILTER_RELINK_UNREAD_CACHE_FIX(2).zip`

## Changes
1. Site-wide IP blacklist enforcement:
   - Applies before serving the login page, employee links, static assets, and API requests.
   - Any IP present in an `EmployeeIPRule` row with `rule_type='block'` is denied site-wide.
   - Employee allow-list behavior remains account-specific and unchanged.
   - The Docker command enables Uvicorn proxy-header handling so `request.client.host` resolves the visitor IP behind Railway ingress.
   - Health endpoints are exempt so Railway can continue health checks.
2. Unread badge:
   - Opening a customer triggers the existing mark-read endpoint immediately, before chat history network loading.
   - The inbox refreshes after the server confirms the read state.
3. Attendance:
   - Main service already suppresses offline alerts while a mapped employee has an active break state.
   - Bot A delivery now retries transient HTTP/network failures and attaches an idempotency event ID, reducing the chance that a delayed/lost break event causes an offline alert or missing statistics.
   - Admin Group Chat ID must exactly match Bot A `GROUP_CHAT_ID`; this is enforced by the existing backend validator and documented in the Bot A setup file.
4. Team branding:
   - `/api/me` now returns the employee's current `team_name`.
   - Employee login links fetch the team's public label and display `X-WALLET G <TEAM NAME>`, e.g. `X-WALLET G SUPER`.
   - The authenticated workspace and browser title use the same team label.
   - Existing role branding remains the fallback when no team is assigned.

## Files changed in this main-service ZIP
- `app/main.py`
- `static/index.html`
- `Dockerfile`
- `PATCH_NOTES_v7.9.18.md` (new)

No database schema migration, destructive SQL, data deletion, account reassignment, or Telegram session changes were added.

## Validation
- Python syntax compilation: to be run against the packaged source.
- Inline JavaScript syntax check: to be run against the packaged HTML.
- ZIP integrity: to be run after packaging.
- Live Railway behavior: not tested from this environment.
