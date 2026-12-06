# New Railway-only URL update

Target application URL:
https://xwalletserver-production.up.railway.app

Changed files:
- app/config.py: default APP_BASE_URL / PUBLIC_APP_URL fallback now points to the new Railway host.
- app/main.py: employee login links use settings.app_base_url with the new Railway host as fallback; /api/admin/app-url now returns the configured APP_BASE_URL with the new host as fallback.
- .env.example: APP_BASE_URL example updated to the new Railway host.
- README.md: documented default employee login URL references updated.

No database schema, database records, Telegram sessions, authentication rules, permissions, or unrelated UI logic were changed.
Set this variable in the new Railway service:
APP_BASE_URL=https://xwalletserver-production.up.railway.app

This ZIP only updates the old-to-new Railway URL references. It does not claim to repair unrelated online-presence, Telegram, or chat-workbench issues.
