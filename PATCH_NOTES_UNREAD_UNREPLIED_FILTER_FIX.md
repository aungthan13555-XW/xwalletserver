# X-WALLET v7.9.8 — Unread / Unreplied filter correction

Scope:
- Calculate incoming unread-message counts using the signed-in user's ReadState for every workspace role, including administrators.
- Keep Unread limited to incoming messages newer than that user's last-read message ID.
- Define Unreplied as a customer whose latest message is inbound AND whose incoming messages have already been marked read by the signed-in user.
- This prevents unread incoming conversations from appearing in both Unread and Unreplied.

Changed application file:
- app/main.py

No database schema, frontend layout, Telegram connection/session logic, employee assignment, chat history, Saved Messages, message sending/deletion, or other business workflows were changed.

Validation:
- Python syntax compilation passed.
- No live Railway deployment or Telegram integration test was performed.
