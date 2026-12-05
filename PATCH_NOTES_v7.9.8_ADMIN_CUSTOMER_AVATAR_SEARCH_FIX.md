# v7.9.8 Admin Customer Avatar + Nickname Search Fix

Scope: only `app/main.py` and `static/index.html` were changed for this request.

- Admin customer list now includes a nickname / Telegram username / phone search field beside the account selectors. Filtering is client-side and applies only to the currently selected Telegram account; assignment controls and underlying records are unchanged.
- Avatar previews load concurrently rather than serially. Failed requests and invalid image responses fall back to the existing Telegram placeholder icon.
- The shared admin/employee avatar endpoint validates cached image signatures. Empty, stale, or non-image cached avatar files are cleared and the endpoint attempts the existing Telegram-account recovery flow. Customer rows, messages, assignments, and database schema are not changed.

Checks performed:
- Python syntax compilation for `app/main.py`: passed.
- JavaScript syntax check with `node --check`: passed.
- ZIP integrity check: passed.
- Railway / live Telegram avatar recovery has not been tested in this environment.
