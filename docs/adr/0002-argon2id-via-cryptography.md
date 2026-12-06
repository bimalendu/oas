# 0002: Argon2id through `cryptography`, not `argon2-cffi`

Status: accepted (phase 1)

## Context
The spec requires argon2id password hashing. The usual library, `argon2-cffi`, last released
on 2025-06-03. That fails the CLAUDE.md rule that a dependency must have a release in the last
6 months.

## Decision
Use `cryptography.hazmat.primitives.kdf.argon2.Argon2id` (cryptography ≥ 44; we pin 51).
`cryptography` is already required for RS256 JWTs and is actively released. Hashes are stored as
standard PHC strings (`$argon2id$v=19$m=…,t=…,p=…$salt$hash`) via `derive_phc_encoded` /
`verify_phc_encoded`, so they stay portable to any other Argon2 implementation.

The default cost is the OWASP baseline: m=19 MiB, t=2, p=1. It is configurable through
`OAS_PASSWORD_HASH_MEMORY_KIB` and `OAS_PASSWORD_HASH_ITERATIONS`. Hashing runs in a worker
thread to keep the event loop free. Unknown accounts are checked against a dummy hash, so login
timing doesn't reveal which emails exist.
