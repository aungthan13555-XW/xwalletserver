# SEX-CHAT V16.0 — Community, Membership and Rewards

V16.0 is based on the supplied V15.6 project. It keeps the existing provider integrations, authentication, payment flows, wallet, admin console and PostgreSQL data model, and adds the following targeted changes.

## Included

- Mobile header uses the full viewport width with a horizontally scrollable action row.
- Added a header heart shortcut for a member's followed creators and an SVG gift-card shortcut.
- Creator follow is persisted per member in PostgreSQL and requires Private Access (Level 2) or higher.
- Shared SEX-CHAT room messages are persisted in PostgreSQL and polled for all signed-in members in the same provider room.
- Standard Pass (Level 1) or higher is required to send room messages. Free members cannot chat.
- Room messages display the member's nickname, membership label and a tier emblem.
- Membership moderation: Gold can remove Free members; Platinum can remove members up to Gold; Diamond can remove members up to Platinum. A room-level ban prevents the removed member from posting again in that room.
- Creator assistant replies use message-intent rules and display the creator name followed by “Assistant”; they are platform-generated responses, not messages from the provider or the real creator.
- Added the requested tip amounts ($0.50, $1, $2, $3, $4, $5, $10, $20, $50, $100, $200 and $500), wallet deductions, ledger entries and room chat tip notices.
- Added a $10 gift-card reward claim. Each claim requires $200 in newly approved deposits since the previous claim. The reward is credited to the wallet and recorded in the ledger. Gold cadence: 20 days; Platinum: 14 days; Diamond: 20 days.
- Added the My Membership benefits comparison below the membership cards.
- Invisible Mode purchase is now enforced server-side for Private Access (Level 2) or higher.
- Live viewing rate changed to $0.50 per minute. Paid sessions are charged at the start of each paid minute after the 10-second preview. Free members receive only the 10-second preview and are limited to five distinct rooms; they cannot chat.
- Provider iframe pointer interaction is disabled and a SEX-CHAT fullscreen control is added. Fullscreen is gated to Private Access (Level 2) or higher.
- Added a Back to Home control to the SEX-CHAT APP page.

## Platinum and Diamond deposit thresholds

The original project only defined Standard ($100), Private ($500) and Gold ($1,000) cumulative approved-deposit thresholds. No Platinum or Diamond deposit amounts were supplied in the request, so V16.0 does not invent them.

Configure these Railway variables after choosing the amounts:

- `PLATINUM_DEPOSIT_THRESHOLD_USD`
- `DIAMOND_DEPOSIT_THRESHOLD_USD`

Diamond must be greater than Platinum, and Platinum must be greater than $1,000. Until these values are configured, the Platinum and Diamond cards remain visible but disabled; their moderation and gift-card rules are ready for those levels once configured.

## Playback limitation

The provider iframe is given the browser's `autoplay` permission and pointer interaction is disabled. A website cannot force unmuted autoplay in every browser: browser autoplay policies and the provider's own embed settings can still require a user gesture or keep audio muted. This cannot be overridden safely from the parent page because the provider player is cross-origin.

## Data and deployment

- No PostgreSQL database is dropped, recreated or reset.
- New tables are created idempotently at server startup: `member_favorites`, `room_chat_messages`, `room_chat_bans`, `creator_tips`, and `gift_card_claims`.
- The ledger constraint is extended to accept `creator_tip` and `gift_card_reward` entries.
- Deploy the ZIP as the new application code and let the existing startup migration run. Keep the existing Railway PostgreSQL service and its data.

## Validation performed

- `node --check server.js`
- `node --check` on each inline JavaScript block in `public/index.html`
- ZIP archive integrity test

A live Railway/PostgreSQL deployment test has not been run from this workspace. Provider playback and unmuted autoplay must be verified in the deployed browser environment.
