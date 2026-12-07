# 0008: The offline client: IndexedDB first, then sync

Status: accepted (phase 2)

## Decision
- **Write locally first.** Every answer goes to IndexedDB (Dexie) before anything is sent:
  `{selected, seq, ts, syncedSeq}` per question. A row is unsynced while `seq > syncedSeq`.
- **Sequence numbers** are time-based and strictly increasing (`max(lastSeq + 1, serverNowMs ×
  1000)`), so the newest answer wins even across devices. The server applies an upsert only when
  the incoming `client_seq` is higher than the stored one, so resending is always safe.
- **Sync loop** (one per session): batches of up to 200 answers, then integrity events, then the
  submit once nothing is unsynced. Only the seq that was sent is marked synced, so a change made
  during the request stays queued. Failures back off from 1 s to 30 s with jitter (so 500
  devices don't retry in step); each request times out after 20 s so a dead connection can't
  hold the queue. A heartbeat runs after 60 s without contact. A 401 refreshes the token once;
  if the session is gone, answers stay on the device until the candidate signs in again.
- **The badge never lies.** It says "All answers saved" only when nothing is queued.
- **Service worker** (hand-written, Cache Storage API): precaches the startup JS, CSS and woff2
  fonts at install; serves navigations network-first with a 4 s fallback to the cached shell;
  serves `/assets/*` and `/bundles/*` cache-first; never touches `/api`. A new version waits
  until every tab is closed, so a deploy never swaps code mid-exam. Staff pages are lazy chunks
  and are not precached.
- **Reload while offline.** The exam route renders even when the session can't be restored
  (network error only), reopening the exam from IndexedDB with the stored `CryptoKey` and the
  cached bundle.

## Consequences
The pilot gate ("zero lost answers") rests on IndexedDB durability: clearing site data before
an offline answer syncs loses it, and the UI says so while anything is pending. Private
browsing modes with no IndexedDB show an error at the first answer.
