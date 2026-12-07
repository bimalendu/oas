import { Dexie, type EntityTable, type Table } from "dexie";

import type { ExamRules, OptionKey } from "../shared/types";

/**
 * Everything a candidate needs to keep working, and to lose nothing, while offline. Answers
 * are written here first and synced afterwards; a row is "unsynced" while seq > syncedSeq.
 */
export interface LocalSession {
  sessionId: string;
  examId: string;
  userId: string;
  paperSetId: string;
  bundleUrl: string;
  bundleSha256: string;
  /** The bundle key as a non-extractable CryptoKey: usable to decrypt, never readable. */
  key: CryptoKey;
  status: "active" | "submitted";
  /** Server-owned times, as epoch milliseconds. */
  deadline: number;
  closeAt: number;
  /** Server clock minus device clock, in milliseconds. */
  skewMs: number;
  lastSeq: number;
  rules: ExamRules;
  /** When the candidate pressed submit (server time, ISO); null until then. */
  submitRequestedAt: string | null;
  /** True once the server has acknowledged the submission. */
  submitConfirmed: boolean;
  /** Device time when the connection dropped; null while online. */
  offlineSince: number | null;
  currentIndex: number;
}

export interface LocalAnswer {
  sessionId: string;
  questionId: string;
  selected: OptionKey[];
  seq: number;
  /** When the answer was given, in server time (ISO). */
  ts: string;
  syncedSeq: number;
  /** The server refused it (given after the deadline). */
  rejected?: boolean;
}

export interface LocalEvent {
  id: string;
  sessionId: string;
  type: "visibility_hidden" | "visibility_visible" | "window_blur" | "fullscreen_exit" | "offline";
  client_ts: string;
  duration_ms?: number;
}

class ExamDatabase extends Dexie {
  sessions!: EntityTable<LocalSession, "sessionId">;
  answers!: Table<LocalAnswer, [string, string]>;
  events!: EntityTable<LocalEvent, "id">;

  constructor() {
    super("oas-exam");
    this.version(1).stores({
      sessions: "sessionId, examId",
      answers: "[sessionId+questionId], sessionId",
      events: "id, sessionId",
    });
  }
}

export const db = new ExamDatabase();

export async function findSession(
  examId: string,
  userId: string,
): Promise<LocalSession | undefined> {
  return db.sessions
    .where("examId")
    .equals(examId)
    .filter((s) => s.userId === userId)
    .first();
}

export async function unsyncedAnswers(sessionId: string, limit = 200): Promise<LocalAnswer[]> {
  return db.answers
    .where("sessionId")
    .equals(sessionId)
    .filter((a) => a.seq > a.syncedSeq)
    .limit(limit)
    .toArray();
}

/** How much is on the device for a session, and how much of it still has to be sent. */
export async function queueCounts(sessionId: string): Promise<{ pending: number; stored: number }> {
  const answers = await db.answers.where("sessionId").equals(sessionId).toArray();
  const events = await db.events.where("sessionId").equals(sessionId).count();
  return {
    pending: answers.filter((a) => a.seq > a.syncedSeq).length + events,
    stored: answers.length,
  };
}
