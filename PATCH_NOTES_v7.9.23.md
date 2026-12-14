# X-WALLET v7.9.23 — targeted follow-up

Base: XWALLET_v7.9.22_REBUILT_FROM_V7.9.21_SCOPED_REACTIONS_ADMIN_QUOTAS.zip

Requested changes only:
1. Removed the SVG/emoji message-reaction feature from the chat UI, including the right-click reaction trigger, picker markup, reaction JavaScript, backend reaction endpoint, and Telegram service reaction sender.
2. Made the three administrator quota controls visible only to the Super Admin while creating an Administrator account.
3. Hid quota details from non-Super-Admin admin-user list responses and UI.
4. When a delegated Administrator creates a child Administrator, quota values are inherited from the creator; they are not user-configurable and are not exposed in that Administrator's interface.

Validation:
- Python compile checks passed.
- Inline JavaScript syntax check passed.
- ZIP integrity check passed.
- No Railway runtime or Telegram live test was performed.
