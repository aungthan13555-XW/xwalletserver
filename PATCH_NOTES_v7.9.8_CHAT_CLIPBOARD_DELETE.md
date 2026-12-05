# X-WALLET v7.9.8 — Chat clipboard and message deletion

## Implemented
- Text paste continues to use the native message composer.
- Pasting an image from the clipboard into the composer sends it through the existing authenticated media upload route.
- Outgoing messages show two separate actions: **Delete for me** and **Delete for everyone**.
- Delete for me writes a per-user hide record in the additive `message_user_hides` table. Other employees and the Telegram chat are unaffected.
- Delete for everyone calls the connected Telegram user account's `delete_messages(..., revoke=True)` API. The CRM row and its local media file are removed only after Telegram confirms the operation.
- Existing access checks (`can_access`) are enforced for both deletion actions.

## Changed files
- `app/models.py` — additive per-user message hide model.
- `app/main.py` — filtered message reads and authenticated delete endpoints.
- `app/telegram_service.py` — Telegram delete helper.
- `static/index.html` — clipboard image paste and delete action controls.
- This patch note.

## Preserved
No intentional changes to Telegram account login/binding, existing send text/media routes, customer assignment, employee roles, Saved Messages, Finding/Chatting workflows, favicon, or Railway environment settings. Existing media upload path is reused for clipboard images.

## Validation
- Python source compilation passed.
- JavaScript syntax check passed.
- Additive ORM table creation passed against isolated SQLite.
- ZIP integrity passed.
- Full pytest collection could not run in this environment because runtime dependencies `python-jose` and `telethon` are not installed. No live Telegram deletion or Railway deployment test was performed.
