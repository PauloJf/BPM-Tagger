# ADR-002: Identity for companion apps

Status: **accepted** (2026-11-10). BPM Tagger's side is built.

## Context

A companion app served behind the same gateway has its own accounts and login, so people sign in
twice. BPM Tagger already has the roles (admin / member / player) and owns the per-user data
(ratings, dislikes and plays, keyed to `admin` / `player:<id>`).

## Options

1. **BPM Tagger is the identity provider.** No new moving parts; the companion keeps its own login.
2. **A small shared auth service.** One more service, database and image to maintain.
3. **OIDC through an existing provider.** One more service for the household to run, and roles
   mapped twice.

## Decision

Option 1, with no shared database and no Python imports:

- One secret, `ECOSYSTEM_SECRET` (32+ characters, environment only), set on both apps. Unset, both
  behave exactly as before.
- `GET /api/ecosystem/token?aud=<app>` gives a signed-in browser a 60-second HMAC-SHA256 token.
  The format is a versioned contract: [identity-token-v1.json](../../contracts/identity-token-v1.json).
- The companion exchanges it, once, for its own normal session.
- Roles: admin → administrator, member → regular account, kiosk players and the guest → no token.
  The role and the account's state are read on every token, so companion sessions should be short:
  disabling an account here ends a session there only at its next exchange.
- Subsonic credentials stay separate, per account.

## Consequences

- The secret is as sensitive as the admin password: whoever has it can sign in to the companion as
  its administrator. It is never logged, shown or sent to a browser.
- Single use is enforced by the app that verifies the token, in memory: a restart within the
  token's 60 seconds forgets which ones were used.
- A companion that links accounts by username trusts BPM Tagger's admin, who creates them here.

Rollback: unset `ECOSYSTEM_SECRET`. No schema change.
