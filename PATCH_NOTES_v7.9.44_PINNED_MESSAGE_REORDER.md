# v7.9.44 — Pinned chat message ordering

Scoped additive change based on `XWALLET_v7.9.43_CUSTOMER_ASSIGNMENT_FIX`.

## Added
- Right-click a chat message and choose **Pin message** / **Unpin message**.
- Pin and unpin requests are sent through the connected Telegram personal account using Telethon.
- A pinned-message strip appears above the conversation and lists every locally pinned message for that customer.
- Each pinned message has **Move up**, **Move down**, **Unpin**, and jump-to-message controls.
- The custom order is stored in the existing PostgreSQL/SQLite `messages` table and survives refreshes and Railway restarts.
- Additive startup migration adds `messages.is_pinned` and `messages.pin_order`; existing rows and data are preserved.

## Scope and synchronization note
- Telegram pin/unpin state is synchronized with Telegram.
- The manual up/down order is stored by X-WALLET in the workspace. Telegram's MTProto API exposes pin/unpin operations but does not expose an arbitrary pin-rank setter, so the custom order is not claimed to reorder Telegram's native pinned-message list.
- Existing customer-level pin/archive state is unchanged.
- No unrelated features, permissions, assignments, chat history, media, voice, forwarding, or notification logic were intentionally changed.
