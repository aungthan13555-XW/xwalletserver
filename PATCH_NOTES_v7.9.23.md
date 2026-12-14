# X-Wallet v7.9.23 — reaction persistence and administrator access fix

Based only on the uploaded X-Wallet v7.9.22 archive.

## Targeted fixes
- Persist the selected message reaction key on the message row after Telegram confirms the reaction.
- Return the saved reaction with chat history and render it immediately using inline SVG, avoiding emoji/encoding glyphs in the workbench.
- Keep Telegram synchronization through the existing Telegram reaction API.
- Allow delegated `admin` users to open the Admin workspace; keep the Channels workspace superadmin-only.
- After account creation, wait for any in-flight admin refresh and perform a fresh reload so newly created administrator accounts appear in the account list.

## Database safety
- Added only an additive `messages.reaction_key` column migration with an empty default. Existing message rows and all other database records remain intact.

## Files changed
- `app/main.py`
- `app/models.py`
- `static/index.html`
- `PATCH_NOTES_v7.9.23.md`

## Validation
- Python syntax compilation and embedded JavaScript syntax validation are run on this archive.
- Live Railway, PostgreSQL, browser, and Telegram integration tests are not available in this environment.
