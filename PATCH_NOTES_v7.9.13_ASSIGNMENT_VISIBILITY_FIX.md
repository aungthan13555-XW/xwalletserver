# v7.9.13 customer assignment visibility patch

Base: XWALLET_v7.9.13_NEW_RAILWAY_LEGACY_PRESENCE_PIN_FIX(2).zip

Changed file: `app/main.py` only.

## Changes
- Employee access to ordinary customers now requires an active row in `assignments` for that exact employee and customer. A Telegram account binding no longer grants access to every ordinary customer under that account.
- Admin workspace filtered by employee now lists only customers actively assigned to that employee, while preserving the existing Saved Messages row for the employee's bound Telegram account.
- Existing assignment revoke/reassign logic, messages, customers, Telegram sessions, and database schema are unchanged.

## Validation
- Python bytecode compilation: passed.
- Source-level checks for assignment-only employee access and admin employee-inbox filtering: passed.
- ZIP integrity: checked after packaging.
- Not performed: live Railway end-to-end test, because this package is not connected to the user's Railway environment.

Deploy this code package to the existing NEW Railway application. Do not run SQL, restore a database, or delete volumes for this code-only patch.
