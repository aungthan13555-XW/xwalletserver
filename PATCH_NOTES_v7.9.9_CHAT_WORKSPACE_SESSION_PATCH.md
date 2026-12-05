# X-WALLET v7.9.9 targeted chat workspace and session patch

## Scope
This patch is based on the supplied v7.9.8 archive. Only these application files are changed:
- `app/models.py`
- `app/main.py`
- `app/security.py`
- `static/index.html`

## Changes
- Adds durable per-user/per-customer workspace state in `customer_user_states` for Archive, Pin, and manual unread.
- Adds a right-click menu to each customer row with Archive/Unarchive, Pin/Unpin, and Mark as Unread.
- Adds an Archived filter to restore archived customers.
- Pins are scoped to the signed-in user; archive and manual-unread state are also user-specific.
- Opening a manually unread customer clears its manual unread flag through the existing read endpoint.
- Customer Profile Nickname is used as the employee-visible inbox/chat display name and receives a check marker after it is saved. Business Label remains displayed as its existing badge.
- Moves browser auth token and presence key from sessionStorage to localStorage so page refreshes/browser restarts on the same browser profile retain the session.
- Issues device-bound bearer tokens. A successful new login deactivates prior active presence sessions for that user; old browser sessions are rejected on their next API/refresh request.
- Extends token lifetime to 10 years, with refresh retaining the same active device session. Explicit logout still clears the local session and marks presence inactive.

## Data safety
- New workspace state uses an additive table. Existing customer, message, assignment, Telegram session, and PostgreSQL rows are not rewritten.
- `Base.metadata.create_all()` creates the new table on deployment.

## Verification
- Python syntax compilation: passed for `app/main.py`, `app/models.py`, and `app/security.py`.
- Browser JavaScript syntax check (`node --check`): passed.
- Existing pytest suite: not executable in this environment because required runtime packages are missing (`python-jose`, `telethon`). No full integration/browser/Railway test was performed.
