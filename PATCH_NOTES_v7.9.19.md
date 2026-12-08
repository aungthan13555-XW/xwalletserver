# X-WALLET v7.9.19 — Clear unread badge immediately on customer open

Base: XWALLET_v7.9.18_EMPLOYEE_IP_PAGE_ACCESS_SECURITY_FIX(1).zip

## Root cause
The existing employee workspace marked a customer as read only after the remote message-history request completed. While the conversation was already selected/open, the inbox badge could remain visible for the duration of history loading and could appear not to clear.

## Fix
- Trigger the existing authenticated `/api/customers/{id}/read` endpoint immediately when a customer is selected, before IndexedDB/network history loading.
- Optimistically clear that customer's unread count in the current inbox model.
- After the server confirms the read state, refresh the inbox so the red unread badge and unread-message count are rendered from persisted server state.
- Removed the old delayed duplicate mark-read request after history loading.

## Files changed
- `static/index.html` only.
- All other application files, including `app/main.py`, are byte-for-byte preserved.

## Data and compatibility
- No database schema or data changes.
- Uses the existing ReadState endpoint; no migrations or SQL scripts.
- Does not change assignment, account filtering, IP security, Telegram sessions, message history, or media caching.

## Validation
- Inline JavaScript syntax check: PASS (if Node.js is available in the build environment).
- ZIP integrity: PASS.
- Live Railway browser test: NOT performed here.
