# X-WALLET targeted repair — based on the user's v7.9.23 backup

Base:
XWALLET_v7.9.23_REMOVE_REACTIONS_SUPERADMIN_ONLY_QUOTAS(1).zip

Changes made only for the requested items:
1. Removed the Social Channels navigation entry and page, plus its unused channel-specific CSS/JS.
2. Made the Telegram Employee Offline Alert and Telegram Employee Attendance Management cards load for both Super Admin and Administrator accounts. Their corresponding admin API endpoints now accept authenticated administrators as well as Super Admins. Employee accounts remain outside the admin dashboard.
3. Replaced raw quota-reached errors with a quota-specific response token that the frontend recognizes and displays in a branded upgrade modal. The modal uses the existing dark admin-dashboard palette and has a functional “立即升级套餐” button.
4. Added a persistent UpgradeContactConfig setting. Only Super Admin can edit/save the Telegram username in the new admin-dashboard card. Authenticated administrators can read the configured contact link so their quota-upgrade modal can open the correct Telegram account. Ordinary employee accounts cannot see the setting or access its API.
5. Kept quota enforcement in place; the upgrade prompt does not bypass quotas.

Files changed:
- app/main.py
- app/models.py
- static/index.html

Validation performed:
- Python compilation passed for app/main.py, app/models.py, app/telegram_service.py.
- Inline JavaScript syntax check passed.
- Social Channels page/nav references removed.
- ZIP integrity check passed.

Not performed:
- No Railway deployment or live PostgreSQL test.
- Telegram deep-link behavior should be verified after the Super Admin saves the contact username.
