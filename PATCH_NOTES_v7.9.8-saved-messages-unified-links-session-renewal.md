# X-WALLET v7.9.8 — Saved Messages consolidation, Telegram links, and session stability

## Changes
1. Employee inbox now displays one unified “Saved Messages / Telegram 收藏夹” entry, instead of one row per assigned Telegram account.
2. Opening the unified entry loads and combines the Saved Messages conversations from all Telegram accounts assigned to the employee. Messages remain associated with their original customer/message IDs for media retrieval.
3. Telegram links in message text are rendered as clickable links:
   - `https://t.me/username`
   - `t.me/username`
   - `@username` (opens `https://t.me/username`)
   Links open in a new tab with `noopener noreferrer`.
4. Added an authenticated session renewal endpoint. The frontend renews active sessions every 25 minutes. New access tokens have a 7-day expiry. Expired/invalid sessions are cleared and the UI asks the user to log in again rather than repeatedly using an invalid token.
5. When a Telegram media attachment returns 404 and cannot be recovered, the chat shows a clear “attachment unavailable” notice rather than leaving an empty media area or silently retrying on every render.

## Preserved
- Existing PostgreSQL schema and customer/message records.
- Telegram account assignment and employee access checks.
- Existing Telegram transport and message APIs.
- Chatting, Finding, customer profiles, and other CRM workflows.

## Validation
- Python source compilation: passed.
- Frontend JavaScript syntax (`node --check`): passed.
- ZIP integrity: passed.
- Full pytest: not completed because this execution environment lacks the installed dependency `python-jose` (`ModuleNotFoundError: jose`).
- Railway live tests, Telegram link click-through, multi-account Saved Messages behavior, and live token renewal have not been run here.

## Important scope note
This package does not migrate the Telegram connection/authentication engine to TDLib. It keeps the existing Telethon transport to avoid claiming an untested migration. The previously requested official TDLib migration remains separate and is not included in this patch.
