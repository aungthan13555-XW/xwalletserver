# X-WALLET v7.9.26 Plan Layout & Subscription Upgrade Center

Base archive: XWALLET_v7.9.25_RESTORE_TOP_ACCOUNT_SELECTOR_ADMIN_CLICK_FIX.zip

Changes requested:
1. Moved the Super Admin-only "套餐升级联系账号" setting into the "创建团队 / 团队管理" card, below the team list. The existing save/refresh handlers and API are retained.
2. Changed the Admin page's primary card grid to six columns on wide desktop screens, with 3/2/1-column responsive layouts at narrower widths. The card contents are constrained to prevent overflow.
3. Replaced the simple quota-limit prompt content with a subscription center containing:
   - Monthly subscription with STARTER / PROFESSIONAL / ENTERPRISE tiers.
   - Annual subscription stating payment for 10 months for 12 months of use.
   - Lifetime purchase option that directs the user to contact the Super Admin.
4. Tier quota summaries use quota values already present in the current application permission choices:
   - STARTER: Telegram 5, employees 5, administrators 1.
   - PROFESSIONAL: Telegram 20, employees 20, administrators 5.
   - ENTERPRISE: Telegram 50, employees 50, administrators unlimited.
5. Monthly/annual/lifetime request buttons open the configured Telegram contact account and include the selected plan details in the prefilled message.

Important scope:
- Only `static/index.html` was modified.
- No backend routes, database schema, existing Telegram auth, quota enforcement, role permissions, account selector, or admin workflows were intentionally changed.
- No prices were invented or displayed because no monthly prices were supplied; the configured Super Admin contact handles price and activation confirmation.

Validation:
- Python compilation passed for app/main.py and app/models.py (unchanged from base).
- Inline JavaScript syntax check passed.
- Structural checks confirmed contact-card placement, responsive 6-column grid, all three plan terms, and scoped modal styling.
- ZIP integrity checked after packaging.

Not performed:
- No live Railway deployment or end-to-end Telegram contact/browser test.
