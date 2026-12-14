# X-WALLET v7.9.28 — Scoped Admin Contact Placement & Employee Manual-Unread Fix

Base: XWALLET_v7.9.27_ADMIN_FIVE_COLUMN_PLAN_LOGOS.zip

Requested changes only:
1. Moved the existing hidden `套餐升级联系账号` card from `创建团队 / 团队管理` into `连接 Telegram 个人账号`, below the Telegram connection controls. The existing hidden-by-default / Super Admin visibility logic, fields, save action, refresh action, and status text are unchanged.
2. Fixed the employee-side `Mark as Unread` action. The employee UI previously retained a local read cursor; the inbox refresh logic could use that cached cursor to clear the just-saved manual-unread flag. After a successful manual-unread API call, the UI now removes that customer's stale local read cursor and immediately updates its local unread state before refreshing the inbox.

Preserved:
- All existing admin page panels and their behavior, including Accounts & Statistics / IP security.
- Five-column admin layout from v7.9.27.
- Existing plan upgrade UI and three logo assets.
- Backend/API/database code and permission logic.
- Other inbox actions (Archive / Pin) and normal read behavior.

Changed files:
- `static/index.html` only.

Validation:
- Inline JavaScript syntax check passed.
- Confirmed the upgrade-contact panel appears exactly once, inside the Telegram connection card and outside Team Management.
- Confirmed `app/main.py` and `app/models.py` are byte-identical to v7.9.27.
- ZIP integrity checked.

Not performed:
- No live Railway deployment/browser test. Please deploy and verify with an employee account that `Mark as Unread` shows the red unread indicator and persists after refresh.
