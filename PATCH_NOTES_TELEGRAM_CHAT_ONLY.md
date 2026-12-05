# X-WALLET v7.9.8 — in-workspace Telegram username chat only

- Reapplied the Saved Messages username click-through behavior so links resolve through the Telegram account that owns the Saved Message and open a CRM customer chat in the employee workspace.
- No favicon HTML, favicon route, favicon file, colors, or browser icon settings were changed in this package.
- The supplied v7.9.8 source archive already contains a gold-toned `static/favicon.ico`. The older v7.7.4 archive supplied in the workspace has no favicon asset, so the non-gold historical icon cannot be recovered from those two archives alone.
- No database schema, Telegram authorization engine, employee management, Finding, Chatting, or other business logic was intentionally changed.
- Validation: Python compilation, JavaScript syntax check, and ZIP integrity check.
- Not live-tested against Railway or a connected Telegram account.
