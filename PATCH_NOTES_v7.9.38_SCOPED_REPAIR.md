# X-WALLET v7.9.38 — Assignment visibility, notification audio, shared read state, and local voice translation

Base: the user-supplied `XWALLET_v7.9.37_MEDIA_CONTEXT_SELECT_FORWARD_JUMP_FIX(1).zip`.

## Requested repairs

1. **Newly assigned customers return to Chatting**
   - When an administrator assigns or bulk-assigns a customer to an employee, the target employee's pre-existing archived flag for that customer is cleared.
   - Existing messages, assignments history, tags, read cursors, and customer records are preserved.
   - The assignment target-role rules remain unchanged: Super Admin can assign across the supported employee roles and departments; delegated-admin rules remain intact.

2. **Restore assignment notification sound**
   - Preserve the existing notification tone and English female-voice selection.
   - Restore the complete spoken message: "You have a new customer. Please check your Chat Workspace."
   - Add browser audio-unlock handling on the first user pointer/key interaction so Chromium autoplay restrictions do not silently suppress subsequent notification sounds.

3. **Synchronize read/unread state across workspaces**
   - Inbox API now returns the durable `last_read_message_id` for the effective workspace owner.
   - The frontend reconciles its temporary local read cursor against the server cursor, allowing an administrator viewing a selected employee workspace and that employee's own workspace to converge on the same red unread indicator.
   - Existing `ReadState` and `CustomerUserState` storage is reused; no database schema migration is added.

4. **Local free voice transcription and translation**
   - Remove the OpenAI API-key dependency from the voice transcription action.
   - Use multilingual `faster-whisper` (CPU/int8, default `tiny`) for local speech-to-text.
   - Use an int8 CTranslate2 M2M-100 418M model for local translation among English (`en`), Chinese (`zh`), and Burmese (`my`).
   - The translation model is downloaded lazily on first use and cached under `/data/xwallet-models` by default.
   - The voice UI now lets the user select English, Chinese, or Burmese and displays both the original transcript and translated result.

## Changed files

- `app/main.py`
- `static/index.html`
- `requirements.txt`

No other project source/assets were modified. No PostgreSQL tables, Telegram sessions, account credentials, customer records, or message history were deleted or recreated.

## Deployment notes

- Deploy the full ZIP so Railway installs the updated `requirements.txt`.
- For persistent model caching, attach a Railway Volume mounted at `/data`. Without a persistent volume, model files may need to download again after a redeploy.
- First voice translation use downloads the multilingual Whisper `tiny` model and the quantized M2M-100 translation model. This requires outbound network access and additional disk/RAM; allow the first request time to complete.
- No `OPENAI_API_KEY` is required for this local voice feature.

## Validation

- Python source compilation: passed.
- Inline JavaScript syntax checks with Node.js: passed.
- ZIP integrity: passed.
- Changed-file comparison against the supplied archive: exactly the three files listed above.
- Not performed: live Railway deployment, live Telegram account assignment/read-receipt tests, model download/inference on Railway, or browser autoplay testing. Those require the user's Railway resources and connected Telegram accounts.
