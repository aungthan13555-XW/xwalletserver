# X-WALLET v7.9.8 — Finding Saved Messages send and chat action button styling

## Targeted changes
- Employee Saved Messages sends now recover the assigned Telegram account's encrypted session on demand when its in-memory Telethon client is missing or disconnected.
- The recovery is serialized per Telegram account, reuses the stored session, verifies authorization, and does not request a new login code. If the stored session is no longer authorized, the API returns a clear reauthorization error.
- Saved Messages sends use the authenticated Telegram account's own input peer (`get_me(input_peer=True)`), matching Telegram's self-chat behavior.
- The employee access check remains unchanged: only the employee explicitly assigned to the Telegram account can access that account's Saved Messages.
- Forward / Delete for me / Delete for everyone buttons now use the same pill background, border, text color, and rounded shape as the top User ID pill.

## Preserved
- No database schema changes.
- No changes to account assignment rules, customer access rules, message history, deletion behavior, or other CRM workflows.
- Only `app/telegram_service.py`, `app/main.py`, and `static/index.html` are modified.

## Validation
- Python AST syntax validation passed for both modified Python modules.
- Inline JavaScript syntax check passed with Node.js.
- ZIP integrity check passed.
- Live Railway deployment and real Telegram message delivery were not run in this environment.
