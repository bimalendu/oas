# 0007: Exam time rules (the server owns the deadline)

Status: accepted (phase 2)

## Decision
- `server_deadline = min(started_at + duration, window_end)`; `close_at = server_deadline +
  offline_grace` (default 5 min). The browser shows a countdown against the server's clock
  (it measures its offset on every response) and submits at zero; the server doesn't trust it.
- An answer counts if the time it was given (`client_ts`, already in server time) is no later
  than `server_deadline + 5 s`. Later answers are refused and the session is flagged
  `answer_after_deadline`.
- Answers that were given in time but arrive after `close_at`, or after the session was
  submitted, are kept: the session is flagged `late_sync`, a `late_sync` event is logged and
  `session.submitted` is emitted again so the result is re-scored.
- A beat task closes sessions past `close_at` every 30 s (`submit_reason = timeout`), through a
  `SECURITY DEFINER` function that lists expired sessions across tenants.
- A submit that reaches the server after `close_at` is recorded with `submit_reason = late`.
- When an exam sets `offline_time_counts = false`, reported offline time extends the deadline
  (never past `window_end`).
- Resuming on a different device needs an admin's approval when the exam says so
  (`device_switch_requires_approval`); the clock keeps running meanwhile.
- Flagged sessions are scored with `status = review`; the candidate sees the score marked as
  provisional.

## Consequences
Clock skew on devices doesn't matter beyond the 5 s tolerance. The grace period is the most
time a disconnected candidate has to get their answers in; after that they still count but the
result is marked for review.
