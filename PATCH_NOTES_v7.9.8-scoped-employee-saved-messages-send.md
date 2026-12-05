# v7.9.8 scoped repair — Telegram send handling and employee Saved Messages

Changes in this patch:
- Employee inbox now includes the Telegram account's Saved Messages only when that Telegram account is explicitly assigned to that employee through `TgAccount.assigned_user_id`.
- `can_access` applies the same account-owner check, so Saved Messages cannot be opened by unrelated employees.
- Employee inbox payload includes `is_saved_messages` and `dialog_folder`; the existing Chatting list visibly labels Saved Messages as “Telegram 收藏夹”.
- Sending errors that explicitly state the Telegram recipient was deleted or blocked are returned as actionable HTTP 409 messages instead of a generic HTTP 502.

Important limitation:
- Telegram's `The specified user was deleted` response means Telegram considers that recipient account deleted. The CRM cannot deliver a message to a deleted Telegram account. This patch makes that condition clear rather than falsely reporting success.
- This patch does NOT migrate the Telegram transport/auth engine to TDLib. It preserves the existing Telethon runtime to avoid breaking existing accounts and chat synchronization. TDLib migration remains a separate compatibility project and is not represented as completed here.

Validation:
- Python source compilation passed.
- Inline JavaScript syntax check passed.
- ZIP integrity check passed.
- Live Railway, real Telegram login, and message-delivery tests were not run in this environment.
