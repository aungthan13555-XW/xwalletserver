# X-WALLET v7.9.15 — Historical media gallery cache and loading fix

Base: `XWALLET_v7.9.14_ASSIGNMENT_VISIBILITY_FIX(1).zip`

## Scope
- Changed `static/index.html` only.
- Historical Photos & Videos gallery now reads the existing IndexedDB media cache before requesting the server.
- Newly fetched gallery media is written to the same persistent cache used by chat media previews.
- Gallery media downloads share a global concurrency limit of three, avoiding a burst of independent requests when many cards enter the viewport.
- Failed media cards show a retry action instead of remaining indefinitely on `Loading…`.
- Existing backend routes, Telegram sessions, assignment visibility, PostgreSQL schema/data, and other UI behavior are unchanged.

## Validation
- Inline JavaScript syntax check: pending runtime validation.
- ZIP integrity: checked when packaged.
- No live Railway/Telegram playback test was performed in this environment.
