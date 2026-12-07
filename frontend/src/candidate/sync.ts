import { ApiError, apiFetch, EXAM_API, isNetworkError } from "../shared/api";
import type { AutosaveResponse, Clock, OptionKey } from "../shared/types";
import { db, queueCounts, unsyncedAnswers, type LocalEvent, type LocalSession } from "./db";

/**
 * Keeps a session's answers flowing to the server.
 *
 * Every change is written to IndexedDB first, then sent. Nothing is removed from the queue
 * until the server has acknowledged it, and a newer local change (higher seq) always stays
 * queued even if an older one is acknowledged meanwhile. The server applies an answer only
 * when its seq is higher than the stored one, so resending is always safe.
 */

export type SyncState = "synced" | "pending" | "offline" | "signedOut" | "failed";

export interface SyncSnapshot {
  state: SyncState;
  pending: number;
  /** Answers held on this device (synced or not). */
  stored: number;
  lastSyncedAt: number | null;
}

export interface ClockUpdate {
  status: "active" | "submitted";
  deadline: number;
  skewMs: number;
  submitConfirmed: boolean;
}

const MIN_BACKOFF_MS = 1_000;
const MAX_BACKOFF_MS = 30_000;
const HEARTBEAT_AFTER_MS = 60_000;
const TICK_MS = 5_000;
const ANSWER_BATCH = 200;
// A request stuck on a dead connection must not hold up the queue.
const REQUEST_TIMEOUT_MS = 20_000;
const EVENT_BATCH = 100;

export function serverNow(skewMs: number): number {
  return Date.now() + skewMs;
}

export class SessionSync {
  private snapshot: SyncSnapshot = { state: "pending", pending: 0, stored: 0, lastSyncedAt: null };
  private readonly listeners = new Set<() => void>();
  private retryTimer: ReturnType<typeof setTimeout> | undefined;
  private tickTimer: ReturnType<typeof setInterval> | undefined;
  private running = false;
  private again = false;
  private failures = 0;
  private lastContact = Date.now();
  private stopped = true;

  constructor(
    readonly sessionId: string,
    private readonly onClock: (update: ClockUpdate) => void,
  ) {}

  // --- React glue (useSyncExternalStore) ---------------------------------------------------

  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };

  getSnapshot = (): SyncSnapshot => this.snapshot;

  private set(patch: Partial<SyncSnapshot>): void {
    this.snapshot = { ...this.snapshot, ...patch };
    this.listeners.forEach((l) => {
      l();
    });
  }

  // --- lifecycle ---------------------------------------------------------------------------

  start(): void {
    if (!this.stopped) return;
    this.stopped = false;
    window.addEventListener("online", this.onOnline);
    window.addEventListener("offline", this.onOffline);
    this.tickTimer = setInterval(this.tick, TICK_MS);
    // A reload may have happened offline: carry on the offline spell, or close it if the
    // connection came back while the page was gone (no "online" event will fire for that).
    void (navigator.onLine ? this.handleOnline() : this.handleOffline());
  }

  stop(): void {
    this.stopped = true;
    window.removeEventListener("online", this.onOnline);
    window.removeEventListener("offline", this.onOffline);
    clearInterval(this.tickTimer);
    clearTimeout(this.retryTimer);
  }

  // --- recording ---------------------------------------------------------------------------

  /** Save an answer on this device (durably) and queue it for the server. */
  async recordAnswer(questionId: string, selected: OptionKey[]): Promise<void> {
    await db.transaction("rw", db.sessions, db.answers, async () => {
      const session = await db.sessions.get(this.sessionId);
      if (!session) throw new Error("Session missing");
      const now = serverNow(session.skewMs);
      // Time-based and strictly increasing, so the latest answer wins even across devices.
      const seq = Math.max(session.lastSeq + 1, Math.floor(now) * 1000);
      const existing = await db.answers.get([this.sessionId, questionId]);
      await db.answers.put({
        sessionId: this.sessionId,
        questionId,
        selected: [...selected].sort(),
        seq,
        ts: new Date(now).toISOString(),
        syncedSeq: existing?.syncedSeq ?? 0,
      });
      await db.sessions.update(this.sessionId, { lastSeq: seq });
    });
    await this.refreshPending();
    this.kick();
  }

  async recordEvent(type: LocalEvent["type"], durationMs?: number, at?: number): Promise<void> {
    const session = await db.sessions.get(this.sessionId);
    if (!session || session.status !== "active") return;
    if (type !== "offline" && !session.rules.integrity_log) return;
    const event: LocalEvent = {
      id: crypto.randomUUID(),
      sessionId: this.sessionId,
      type,
      client_ts: new Date(at ?? serverNow(session.skewMs)).toISOString(),
    };
    if (durationMs !== undefined) event.duration_ms = Math.max(0, Math.round(durationMs));
    await db.events.add(event);
    await this.refreshPending();
    this.kick();
  }

  /** Record the submission locally; it is sent once every answer has reached the server. */
  async submit(at?: number): Promise<void> {
    const session = await db.sessions.get(this.sessionId);
    if (!session || session.submitRequestedAt) return;
    const when = Math.min(at ?? serverNow(session.skewMs), serverNow(session.skewMs));
    await db.sessions.update(this.sessionId, { submitRequestedAt: new Date(when).toISOString() });
    this.kick();
  }

  // --- the loop ----------------------------------------------------------------------------

  /** Run a sync pass now (or right after the one in progress). */
  kick = (): void => {
    if (this.stopped) return;
    clearTimeout(this.retryTimer);
    this.retryTimer = undefined;
    if (this.running) {
      this.again = true;
      return;
    }
    void this.run();
  };

  private tick = (): void => {
    if (this.running || this.retryTimer !== undefined) return;
    const idle = Date.now() - this.lastContact;
    if (this.snapshot.pending > 0 || idle >= HEARTBEAT_AFTER_MS) this.kick();
  };

  private async run(): Promise<void> {
    this.running = true;
    try {
      do {
        this.again = false;
        await this.pass();
      } while (this.shouldRunAgain());
      this.failures = 0;
      await this.refreshPending();
      this.set({
        state: this.snapshot.pending > 0 ? "pending" : "synced",
        lastSyncedAt: Date.now(),
      });
    } catch (error) {
      await this.refreshPending();
      this.failures += 1;
      if (error instanceof ApiError && error.status === 401) {
        this.set({ state: "signedOut" });
      } else if (
        isNetworkError(error) ||
        (error instanceof ApiError && (error.status >= 500 || error.status === 429))
      ) {
        this.set({ state: "offline" });
      } else {
        this.set({ state: "failed" });
      }
      this.scheduleRetry();
    } finally {
      this.running = false;
    }
  }

  private shouldRunAgain(): boolean {
    return this.again && !this.stopped;
  }

  private scheduleRetry(): void {
    if (this.stopped) return;
    const base = Math.min(MAX_BACKOFF_MS, MIN_BACKOFF_MS * 2 ** Math.min(this.failures - 1, 5));
    const delay = base / 2 + Math.random() * (base / 2); // jitter, so 500 devices don't retry in step
    this.retryTimer = setTimeout(() => {
      this.retryTimer = undefined;
      this.kick();
    }, delay);
  }

  private async pass(): Promise<void> {
    const sent = (await this.sendAnswers()) + (await this.sendEvents());
    const session = await db.sessions.get(this.sessionId);
    if (!session) return;
    if (session.submitRequestedAt && !session.submitConfirmed) {
      if ((await unsyncedAnswers(this.sessionId, 1)).length === 0) await this.sendSubmit(session);
      else this.again = true;
    } else if (sent === 0 && Date.now() - this.lastContact >= HEARTBEAT_AFTER_MS) {
      const clock = await this.timed<Clock>(`/sessions/${this.sessionId}/heartbeat`, {
        method: "POST",
      });
      await this.applyClock(clock.body, clock.skewMs);
    }
  }

  // eslint-disable-next-line @typescript-eslint/no-unnecessary-type-parameters -- callers name the response shape
  private async timed<T>(
    path: string,
    options: { method: string; body?: unknown },
  ): Promise<{ body: T; skewMs: number | null }> {
    const t0 = Date.now();
    const body = await apiFetch<T>(`${EXAM_API}${path}`, {
      ...options,
      signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS),
    });
    const t1 = Date.now();
    this.lastContact = t1;
    const serverTime = (body as { server_time?: string }).server_time;
    // The server's clock at the midpoint of the request, less ours: good to a few hundred ms.
    const skewMs = serverTime ? Date.parse(serverTime) - (t0 + t1) / 2 : null;
    return { body, skewMs };
  }

  private async sendAnswers(): Promise<number> {
    const batch = await unsyncedAnswers(this.sessionId, ANSWER_BATCH);
    if (batch.length === 0) return 0;
    let response: AutosaveResponse;
    let skewMs: number | null;
    try {
      ({ body: response, skewMs } = await this.timed<AutosaveResponse>(
        `/sessions/${this.sessionId}/responses`,
        {
          method: "PUT",
          body: {
            answers: batch.map((a) => ({
              question_id: a.questionId,
              selected: a.selected,
              client_seq: a.seq,
              client_ts: a.ts,
            })),
          },
        },
      ));
    } catch (error) {
      if (error instanceof ApiError && (error.status === 400 || error.status === 422)) {
        // The server will never take this batch; park it rather than block every later answer.
        await this.markSent(batch, new Set(batch.map((a) => a.questionId)));
      }
      throw error;
    }
    await this.markSent(batch, new Set(response.rejected));
    await this.applyClock(response, skewMs);
    return batch.length;
  }

  private async markSent(
    batch: { questionId: string; seq: number }[],
    rejected: Set<string>,
  ): Promise<void> {
    await db.transaction("rw", db.answers, async () => {
      for (const sent of batch) {
        const current = await db.answers.get([this.sessionId, sent.questionId]);
        if (!current) continue;
        // Only what was sent counts as synced; a newer change made meanwhile stays queued.
        await db.answers.update([this.sessionId, sent.questionId], {
          syncedSeq: Math.max(current.syncedSeq, sent.seq),
          rejected: current.seq === sent.seq && rejected.has(sent.questionId),
        });
      }
    });
  }

  private async sendEvents(): Promise<number> {
    const batch = await db.events
      .where("sessionId")
      .equals(this.sessionId)
      .limit(EVENT_BATCH)
      .toArray();
    if (batch.length === 0) return 0;
    const { body } = await this.timed<{ recorded: number; server_deadline: string }>(
      `/sessions/${this.sessionId}/events`,
      {
        method: "POST",
        body: {
          events: batch.map((e) => ({
            id: e.id,
            type: e.type,
            client_ts: e.client_ts,
            ...(e.duration_ms === undefined ? {} : { duration_ms: e.duration_ms }),
          })),
        },
      },
    );
    await db.events.bulkDelete(batch.map((e) => e.id));
    const session = await db.sessions.get(this.sessionId);
    if (session) {
      await this.applyClock(
        { status: session.status, server_deadline: body.server_deadline },
        null,
      );
    }
    return batch.length;
  }

  private async sendSubmit(session: LocalSession): Promise<void> {
    const { body, skewMs } = await this.timed<Clock>(`/sessions/${this.sessionId}/submit`, {
      method: "POST",
      body: { client_ts: session.submitRequestedAt },
    });
    await db.sessions.update(this.sessionId, { submitConfirmed: true });
    await this.applyClock(body, skewMs);
  }

  private async applyClock(
    clock: { status: "active" | "submitted"; server_deadline: string },
    skewMs: number | null,
  ): Promise<void> {
    const session = await db.sessions.get(this.sessionId);
    if (!session) return;
    const patch: Partial<LocalSession> = {
      status: clock.status,
      deadline: Date.parse(clock.server_deadline),
    };
    if (skewMs !== null) patch.skewMs = skewMs;
    // Submitted on the server (by the candidate or by the deadline sweeper).
    if (clock.status === "submitted") patch.submitConfirmed = true;
    await db.sessions.update(this.sessionId, patch);
    this.onClock({
      status: clock.status,
      deadline: patch.deadline ?? session.deadline,
      skewMs: patch.skewMs ?? session.skewMs,
      submitConfirmed: patch.submitConfirmed ?? session.submitConfirmed,
    });
  }

  private async refreshPending(): Promise<void> {
    const { pending, stored } = await queueCounts(this.sessionId);
    // Never claim "all saved" while something is still queued.
    const state = pending > 0 && this.snapshot.state === "synced" ? "pending" : this.snapshot.state;
    this.set({ pending, stored, state });
  }

  // --- connectivity ------------------------------------------------------------------------

  private onOnline = (): void => {
    void this.handleOnline();
  };

  private onOffline = (): void => {
    void this.handleOffline();
  };

  private handleOffline = async (): Promise<void> => {
    const session = await db.sessions.get(this.sessionId);
    if (session && session.offlineSince === null) {
      await db.sessions.update(this.sessionId, { offlineSince: Date.now() });
    }
    this.set({ state: "offline" });
  };

  private handleOnline = async (): Promise<void> => {
    const session = await db.sessions.get(this.sessionId);
    if (session?.offlineSince != null) {
      const since = session.offlineSince;
      await db.sessions.update(this.sessionId, { offlineSince: null });
      // If the exam doesn't count offline time, the server extends the deadline by this much.
      await this.recordEvent("offline", Date.now() - since, since + session.skewMs);
    }
    this.failures = 0;
    this.kick();
  };
}
