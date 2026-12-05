# X-WALLET CHAT SERVER v7.8.4 — Admin supervision, Online Service and inbox refresh

## Changes
- Delegated Administrator accounts now receive the employee service overview and personal staff statistics panels. The `/api/admin/stats` route is available to authenticated administrators so they can monitor staff activity without manually adding `stats.view`.
- Employee inbox entries now use the Telegram-synced display name (`real_name`, then `@username`, then the existing alias) instead of always replacing it with `Customer-xxxxx`. Telegram phone numbers, numeric IDs and access hashes remain excluded from customer list metadata.
- Added the `Online Service` employee role and `/online-service/{username}` login route. Its login and in-app brand is `X-WALLET ONLINE SERVICE`.
- Online Service opens only the chat workspace, sees incoming conversations from the Telegram personal accounts bound to that Online Service user, without customer assignment, and can reply. Saved Messages remains unavailable to Online Service. The account can optionally be selected as the owner of a connected Telegram personal account for administration/attendance mapping; customer assignment is not required.
- Online Service is included in staff statistics and attendance identity mapping.
- Inbox polling is reduced to 2.5 seconds. When a customer-assignment notification arrives, the employee inbox refreshes immediately and the currently open conversation reloads if it is the newly assigned customer.
- Chat opening now displays a loading state, protects against out-of-order customer selection responses, and shows a recoverable error if message loading fails.

## Preserved
- No destructive database migration and no deletion or reset of existing data.
- Existing Telegram sessions, accounts, customer/message history, assignments, tags, teams, employee credentials, permissions, attendance records and audit history are retained.
- Online Service is not automatically assigned customer ownership; it is an account-bound service inbox role; incoming customers are not individually assigned.
- Chatting and Finding continue to use assignment-based customer access.
- Existing superadmin access and existing administrator management controls remain.

## Deployment and acceptance
1. Back up the existing Railway PostgreSQL database and keep the current Railway Volume.
2. Deploy this package to the existing X-WALLET web service. Do not create a new database or change Telegram API credentials, JWT secret, session encryption key, or Bot A settings.
3. Log in as a delegated Administrator and confirm the service overview and personal staff statistics load.
4. Create an Online Service user. Confirm its generated link uses `/online-service/<username>` and its login page reads `X-WALLET ONLINE SERVICE`.
5. Bind a connected Telegram personal account to the Online Service user, then verify a new inbound message from that account appears without customer assignment and can be answered from the workspace.
6. Assign a test customer to a Chatting employee. Confirm the customer appears automatically within a few seconds, displays the Telegram-synced name, and loads the existing conversation history.
7. Verify Online Service cannot open Telegram Saved Messages and cannot see administrator-only controls.
8. Run the existing 50-user concurrency and 24-hour soak tests before declaring production readiness.

## Verification performed in the package workspace
- Python syntax compilation: passed.
- Inline frontend JavaScript syntax check: passed.
- Pytest collection could not start in the workspace because the environment is missing the `python-jose` dependency (`ModuleNotFoundError: jose`). Run tests in the project's normal environment after installing `requirements.txt`.
