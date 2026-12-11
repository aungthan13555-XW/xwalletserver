SEX-CHAT V16.6

Changes limited to public/index.html:
- AI support chat history expands to fill available panel height; composer remains anchored at the bottom.
- Chaturbate embedded player is shifted upward to crop the provider header strip.
- BongaCash embedded player is shifted upward and slightly right, with a larger crop viewport.
- Member-facing provider iframes are non-interactive and cannot receive pointer/touch input.

Important technical limitation:
Chaturbate, Stripchat/Stripcash and BongaCash are third-party cross-origin iframe players. The parent SEX-CHAT page cannot access or operate their internal sound or quality controls, and an admin page cannot remotely operate controls inside those frames. With member iframe interaction disabled, members also cannot click the provider's internal unmute or quality controls. A real admin-managed sound/quality feature requires a documented provider player API or provider-issued controllable player integration. No fake admin control was added.

No server.js, admin.html, database, environment variables, or other project files were changed.
