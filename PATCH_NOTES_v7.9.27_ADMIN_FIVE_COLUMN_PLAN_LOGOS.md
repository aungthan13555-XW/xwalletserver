# X-WALLET v7.9.27 Admin Layout & Plan Logo Patch

Base: XWALLET_v7.9.26_PLAN_UPGRADE_CENTER_SIX_COLUMN_LAYOUT.zip

Requested changes:
1. Moved the complete "账号与统计" card, including employee IP security management and its existing controls, inside "创建团队 / 团队管理", below the team and upgrade-contact settings.
2. Reduced the primary admin card grid from six columns to five on wide desktop screens. Existing responsive breakpoints remain in place.
3. Styled the upgrade modal scrollbar with a dark navy track and muted blue thumb matching the admin panel background.
4. Split the user-supplied transparent three-plan logo strip into three individual transparent PNG assets and placed the corresponding logo inside each STARTER / PROFESSIONAL / ENTERPRISE tier card.

Files changed:
- static/index.html
- static/assets/plan-starter.png (new)
- static/assets/plan-professional.png (new)
- static/assets/plan-enterprise.png (new)

No backend, API, database, quota enforcement, account permissions, or unrelated workflows were changed.

Validation:
- Inline JavaScript syntax check passed.
- Verified there is exactly one Accounts & Statistics panel and that it is nested under the Team Management card.
- Verified the wide-screen five-column grid rule and scrollbar styling.
- Verified app/main.py is byte-identical to the base archive.
- ZIP integrity checked after packaging.

Not performed:
- No live Railway/browser deployment test.
