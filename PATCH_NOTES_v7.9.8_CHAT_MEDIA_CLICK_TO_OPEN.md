# v7.9.8 Chat Media Click-to-Open Fix

Scope: `static/index.html` only.

- Clicking an image in a chat message opens the full-size media viewer.
- Clicking a video preview or its expand control opens the video viewer with playback controls.
- Both incoming customer media and outgoing employee media use the same handlers.
- The viewer closes with the close button, backdrop click, or Escape.
- All media attachments returned for the currently loaded conversation are hydrated, not only the newest eight, so older visible messages can also be opened.
- No API routes, database schema, Telegram sessions, or other application modules were changed.

Checks: inline JavaScript syntax passed with Node.js; ZIP integrity verified after packaging. No live Railway/Telegram media playback test was performed.
