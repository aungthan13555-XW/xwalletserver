# X-WALLET v7.9.8 — Finding unread indicators and navigation fix

Scope of this patch:
- Expose the latest message direction and sender label in the inbox API response.
- Display a per-customer unread message counter in the employee inbox list.
- For customers whose latest message is inbound, show the sender label and the number of unread incoming messages.
- Hide the Social Channels shortcut from Finding employees, matching the Chatting employee navigation. Admin navigation remains unchanged.

Only these application files were changed:
- app/main.py
- static/index.html

No database schema, account assignment, Telegram sessions, chat history, employee permissions, or other business workflows were intentionally changed.

Validation:
- Python application modules compile successfully.
- Inline JavaScript passes `node --check`.
- Live Railway and Telegram message delivery tests were not run.
