# X-WALLET v7.9.36 — Chat Workspace Additions

Base: `XWALLET_v7.9.35_AI_ENTER_UNREAD_SYNC_FIX(3).zip`

## Changes
- Added message right-click actions: Go to Message, Forward, Select.
- Added multi-message selection, cancellation, and sequential forwarding to one Telegram customer under the same connected Telegram account.
- Expanded the customer shared-items window with Photos & Videos, Shared Links, Saved Messages, Files, Voice Messages, and Chat Messages.
- Kept image, video, file, and audio playback through the existing authenticated media endpoint.
- Removed the voice transcription/translation button from voice-message playback and the Voice Messages list.
- Added dark shared-items styling, horizontal tab scrolling, contained vertical scrolling, and responsive selection controls.
- Added real-time `UpdateReadHistoryInbox` handling plus a Telegram read-watermark refresh endpoint. When the linked Telegram account reads incoming customer messages, the local CRM read cursor advances for actively assigned employees; periodic refresh reconciles missed inbox updates after reconnects. `read_outbox_max_id` continues to update outgoing message read checks. Browser refresh is throttled to once per customer per 15 seconds.

## Files changed
- `app/main.py`
- `app/telegram_service.py`
- `static/index.html`

No database schema changes, migrations, environment-variable changes, or dependency changes.

## Validation
- Python syntax compilation: passed.
- Inline JavaScript syntax checks (`node --check`): passed.
- ZIP integrity check: passed.
- Existing pytest suite could not be collected in this runtime because project dependencies `python-jose` and `telethon` are not installed here. No claim of full integration testing is made.
