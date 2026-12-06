# v7.9.12 New Railway URL fix

Only two runtime files changed:
- app/config.py: default APP_BASE_URL/PUBLIC_APP_URL now points to the new Railway host.
- app/main.py: employee login-link creation and /api/admin/app-url now use settings.app_base_url, with the new Railway host as fallback.

No database schema, database records, Telegram sessions, authentication logic, or unrelated UI behavior was changed.

Deployment note:
Set APP_BASE_URL=https://xwalletserver-production.up.railway.app in the new Railway service Variables. This explicit variable overrides the default.
