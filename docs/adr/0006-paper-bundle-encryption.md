# 0006: Encrypted paper bundles and who holds the keys

Status: accepted (phase 2)

## Context
Candidates on weak connections must be able to download the paper ahead of time, but nobody
may read it before their exam starts. Answer keys must never leave the server.

## Decision
- Publishing a paper makes 1–8 sets. Each set is a JSON bundle (questions, options, and images
  as `data:` URIs; no answer keys), encrypted with its own random AES-256-GCM key. The blob is
  `nonce(12) || ciphertext || tag` (the WebCrypto layout) and the AAD binds it to the set id.
- Bundles are content-addressed (`{tenant}/{set}/{sha256[:32]}.bin`) and immutable, so the CDN,
  NGINX and the service worker may cache them forever. The client checks the SHA-256 before use.
- Each bundle key is stored wrapped under a key-encryption key (`OAS_BUNDLE_KEK`, AES-256-GCM
  with the set id as AAD), shared by core-api and exam-api. exam-api unwraps it and hands the
  key to a candidate only in the response to `POST /sessions/start`, inside the window.
- The browser imports the key as a **non-extractable** `CryptoKey` and keeps it in IndexedDB,
  so a started exam can be reopened offline after a reload. Script on the page can use the key
  but never read its bytes. The session (and key) is deleted once the submission and every
  answer have reached the server.
- At publish, each set's answer key is copied into `paper_set_items.correct_keys`, which can't
  be updated. Scoring uses that snapshot, so later edits to a question can't change results.

## Consequences
Losing the KEK makes published papers unreadable; it belongs in Secrets Manager (SaaS) or the
install's secret store (self-hosted), and rotating it means re-wrapping the stored keys. A
candidate with a started exam holds the key on their device until submission; that is the
cost of offline resume and is no wider than the decrypted paper on their screen.
