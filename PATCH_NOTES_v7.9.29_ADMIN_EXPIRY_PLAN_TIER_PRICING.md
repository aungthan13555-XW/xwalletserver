# X-WALLET v7.9.29 — Administrator Expiry, Plan Tier Gates & Upgrade Pricing

Base: `XWALLET_v7.9.28_ADMIN_CONTACT_EMPLOYEE_UNREAD_FIX.zip`

## Requested changes

1. Super Admin's `创建员工 / 管理员` form now shows administrator login validity and plan tier controls only when creating an Administrator:
   - 10 seconds (test), 1 day, 7 days, 1 month, 3 months, 6 months, 1 year.
   - Optional exact local date/time override; server stores the resulting UTC timestamp.
   - STARTER / PROFESSIONAL / ENTERPRISE tier selection.
2. Administrator expiry is enforced server-side at password login, 2FA verification, and every authenticated API request. At expiry the account is automatically disabled, active sessions are invalidated, and further login is denied. The browser also schedules logout at the exact expiry time while the session is open.
3. Super Admin's existing `恢复账号` action unlocks an expired administrator and clears the old expiry deadline. This is the explicit reactivation path requested.
4. STARTER administrator accounts cannot use offline-alert or attendance configuration/record APIs. Their offline-notification and attendance panels remain visible but inputs are covered by a plan-upgrade overlay; clicking it opens the existing X-WALLET plan upgrade center. PROFESSIONAL and ENTERPRISE retain access. Super Admin is unaffected.
5. Upgrade center monthly prices:
   - STARTER: $100 / month.
   - PROFESSIONAL: $200 / month.
   - ENTERPRISE: $500 / month.
   Annual prices show crossed-out list price and discounted price: $1,200 → $1,000; $2,400 → $2,000; $6,000 → $5,000, with 2 months included. Annual and monthly contact requests include the selected USD price. Lifetime option remains unchanged.
6. Admin account list now displays plan tier, expiry timestamp, and expired-lock state.

## Database compatibility

Added nullable `users.expires_at`, `users.expired_locked` (default false), and `users.plan_tier` (default PROFESSIONAL) through additive migration logic. Existing users retain current behavior and existing data is not deleted or rewritten. Existing administrators default to PROFESSIONAL so this change does not unexpectedly remove existing feature access.

## Changed files

- `app/main.py`
- `app/models.py`
- `static/index.html`
- This patch note.

No other application files were changed. Existing quota limits, Telegram connections, assignments, chat history, unread handling, team management, upgrade contact configuration, and plan logo assets were retained.

## Validation

- Python `compileall`: passed.
- Inline JavaScript `node --check`: passed.
- Isolated checks for all expiry duration options, invalid/past expiry rejection, and STARTER vs PROFESSIONAL feature gating: passed.
- ZIP integrity: checked after packaging.
- Full pytest suite could not be executed in this environment because runtime dependencies are not installed and package installation was unavailable (network/DNS unavailable). This is an environment limitation, not a passing test result.
- No live Railway deployment or live PostgreSQL migration test was performed. The migration is additive; back up the Railway PostgreSQL database before deployment as standard practice.
