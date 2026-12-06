# 0003: Access tokens, rotating refresh tokens and CSRF

Status: accepted (phase 1)

## Decision
- **Access token**: an RS256 JWT, 15 minutes, held only in browser memory. Claims: `iss`,
  `aud`, `sub` (user id), `tid` (tenant id), `roles`, `iat`, `exp`, `jti`. `kid` is the
  RFC 7638 thumbprint of the public key.
- **JWKS**: core-api publishes `/.well-known/jwks.json`. Other services verify through
  `oas_common.auth.JWKSKeySource`, which caches the set for 5 minutes and refetches when it sees
  an unknown `kid` (at most every 30 s), so key rotation needs no restart.
- **Refresh token**: an opaque 256-bit secret in the `oas_refresh` cookie (`HttpOnly; Secure;
  SameSite=Strict; Path=/api/identity/v1/auth`). The cookie value is `<tenant_id>.<secret>`,
  so the lookup can run under that tenant's RLS. Only the SHA-256 hash is stored. Each refresh
  rotates the token within its *family*. Presenting a rotated token is treated as theft: the
  whole family is revoked and the legitimate holder must sign in again.
- **CSRF**: the cookie-authenticated endpoints (`/auth/refresh`, `/auth/logout`) require an
  `X-CSRF-Token` header equal to the readable `oas_csrf` cookie (double submit). This is on
  top of `SameSite=Strict`.
- Because of reuse detection, concurrent refreshes would sign the user out. The PWA serialises
  them: one in-flight promise per tab, and a Web Lock (`navigator.locks`) across tabs.
- Role changes reach the access token on the next refresh (at most 15 minutes).

## Rate limits
Login is limited per IP + account (10 per 5 min), per IP (600/min) and per tenant (6000/min),
with counters in Valkey. The per-IP limit is generous because an exam hall can put hundreds of
candidates behind one NAT address. If Valkey is unreachable, limiting fails open, so a cache
outage can't lock out a whole exam.
