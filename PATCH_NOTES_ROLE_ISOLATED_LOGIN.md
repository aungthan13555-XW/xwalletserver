# X-WALLET v7.9.8 — role-isolated login fix

## Root cause addressed
The root `/` page displayed the Super Admin brand but did not enforce Super Admin role at login. It could therefore accept an employee account if the browser autofilled that employee's saved username/password. The browser credential manager could also refill saved credentials into the login fields.

## Changes
- Treat `/` and `/superadmin-login` as Super Admin-only login pages.
- Add optional role and username constraints to the login request; the backend validates them before issuing a session or 2FA challenge.
- Keep employee login routes tied to their route role and username. Legacy `/login/<username>` links retain the existing allowed legacy roles.
- Use a new session-storage namespace (`v5`) separated by route role and username, so older shared/stale v4 tokens are not reused.
- Disable browser autofill on login fields and clear delayed autofill on the Super Admin login page.
- Clear the matching session token and presence key on failed role validation and logout; clear the password field.

## Preserved
No database schema or migration changes. No Telegram engine, Telegram sessions, employee records, teams, Finding/Chatting workflows, customer history, message sending, saved messages, favicon assets, or Railway environment variables were intentionally changed.

## Validation
- Python source compilation passed.
- Inline JavaScript syntax check passed.
- ZIP integrity check passed.
- Only `app/main.py`, `static/index.html`, and this note were changed/added in this patch.

## Deployment note
Deploy the full ZIP as the application source. The login separation is enforced by the updated frontend and backend. Browser password-manager settings are outside the website's control; the Super Admin login page now suppresses and clears autofilled credentials, but a user can still choose to manually autofill credentials from the browser.
