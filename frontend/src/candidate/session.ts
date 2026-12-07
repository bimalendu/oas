import { apiFetch, EXAM_API } from "../shared/api";
import type { Bundle, SessionState, StartResponse } from "../shared/types";
import { decryptBundle, importBundleKey, loadBundleBytes } from "./crypto";
import { db, type LocalSession } from "./db";
import { deviceId } from "./device";

function skewFrom(serverTime: string, t0: number, t1: number): number {
  return Date.parse(serverTime) - (t0 + t1) / 2;
}

/**
 * Start (or resume, on the same or an approved device) the exam on the server, then keep
 * what is needed to carry on offline. Throws ApiError with a code for the start's 409s:
 * exam_not_open, exam_closed, already_submitted, device_approval_required.
 */
export async function startSession(examId: string, userId: string): Promise<LocalSession> {
  const t0 = Date.now();
  const started = await apiFetch<StartResponse>(`${EXAM_API}/sessions/start`, {
    method: "POST",
    body: { exam_id: examId, device_id: deviceId() },
  });
  const t1 = Date.now();
  const state = await apiFetch<SessionState>(`${EXAM_API}/sessions/${started.session_id}/state`);
  const key = await importBundleKey(started.key);

  return db.transaction("rw", db.sessions, db.answers, async () => {
    const existing = await db.sessions.get(started.session_id);
    let lastSeq = existing?.lastSeq ?? 0;
    // Bring in answers saved from another device (or before a cleared browser), unless
    // this device holds a newer one.
    for (const saved of state.answers) {
      const local = await db.answers.get([started.session_id, saved.question_id]);
      if (!local || local.seq < saved.client_seq) {
        await db.answers.put({
          sessionId: started.session_id,
          questionId: saved.question_id,
          selected: saved.selected,
          seq: saved.client_seq,
          ts: started.server_time,
          syncedSeq: saved.client_seq,
        });
      }
      lastSeq = Math.max(lastSeq, saved.client_seq);
    }
    const session: LocalSession = {
      sessionId: started.session_id,
      examId,
      userId,
      paperSetId: started.paper_set_id,
      bundleUrl: started.bundle_url,
      bundleSha256: started.bundle_sha256,
      key,
      status: started.status,
      deadline: Date.parse(started.server_deadline),
      closeAt: Date.parse(started.close_at),
      skewMs: skewFrom(started.server_time, t0, t1),
      lastSeq,
      rules: started.rules,
      submitRequestedAt: existing?.submitRequestedAt ?? null,
      submitConfirmed: started.status === "submitted" || (existing?.submitConfirmed ?? false),
      offlineSince: existing?.offlineSince ?? null,
      currentIndex: existing?.currentIndex ?? 0,
    };
    await db.sessions.put(session);
    return session;
  });
}

export async function openBundle(session: LocalSession): Promise<Bundle> {
  const bytes = await loadBundleBytes(session.bundleUrl, session.bundleSha256);
  return decryptBundle(bytes, session.key, session.paperSetId);
}

export async function loadAnswers(sessionId: string) {
  return db.answers.where("sessionId").equals(sessionId).toArray();
}

/** Forget a finished session once the server has everything (keeps nothing sensitive). */
export async function forgetSession(sessionId: string): Promise<void> {
  await db.transaction("rw", db.sessions, db.answers, db.events, async () => {
    await db.answers.where("sessionId").equals(sessionId).delete();
    await db.events.where("sessionId").equals(sessionId).delete();
    await db.sessions.delete(sessionId);
  });
}
