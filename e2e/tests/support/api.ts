import { expect, type APIRequestContext } from "@playwright/test";

import { staffCredentials } from "./staff";

/** ProseMirror JSON for plain text, optionally followed by an inline formula. */
export function doc(text: string, latex?: string): object {
  const content: object[] = [{ type: "text", text }];
  if (latex) content.push({ type: "mathInline", attrs: { latex } });
  return { type: "doc", content: [{ type: "paragraph", content }] };
}

export interface QuestionSpec {
  text: string;
  latex?: string;
  type?: "single" | "multiple";
  locale?: "en" | "or";
  options: string[];
  /** Indexes into options. */
  correct: number[];
}

export interface Candidate {
  id: string;
  roll: string;
  password: string;
}

/** Seeds data through the API as the run's staff user (admin + author + reviewer). */
export class Api {
  private token = "";

  constructor(private readonly ctx: APIRequestContext) {}

  private async signIn(): Promise<void> {
    const staff = staffCredentials();
    const r = await this.ctx.post("/api/identity/v1/auth/login", {
      data: { tenant: staff.tenant, login: staff.email, password: staff.password },
    });
    expect(r.ok(), await r.text()).toBeTruthy();
    this.token = ((await r.json()) as { access_token: string }).access_token;
  }

  async call<T>(method: "GET" | "POST" | "PUT", path: string, data?: unknown): Promise<T> {
    if (!this.token) await this.signIn();
    const send = () =>
      this.ctx.fetch(path, {
        method,
        headers: { Authorization: `Bearer ${this.token}` },
        ...(data === undefined ? {} : { data }),
      });
    let r = await send();
    if (r.status() === 401) {
      await this.signIn();
      r = await send();
    }
    expect(r.ok(), `${method} ${path}: ${String(r.status())} ${await r.text()}`).toBeTruthy();
    return (r.status() === 204 ? undefined : await r.json()) as T;
  }

  async approvedQuestion(spec: QuestionSpec): Promise<string> {
    const keys = ["A", "B", "C", "D", "E", "F", "G", "H"];
    const q = await this.call<{ id: string }>("POST", "/api/content/v1/questions", {
      type: spec.type ?? "single",
      locale: spec.locale ?? "en",
      tags: ["e2e"],
      body: doc(spec.text, spec.latex),
      options: spec.options.map((o, i) => ({ key: keys[i], body: doc(o) })),
      correct_keys: spec.correct.map((i) => keys[i]),
    });
    await this.call("POST", `/api/content/v1/questions/${q.id}/submit`);
    await this.call("POST", `/api/content/v1/questions/${q.id}/review`, { decision: "approve" });
    return q.id;
  }

  async publishedPaper(
    title: string,
    sections: { title: string; correct: string; wrong: string; questions: string[] }[],
    setCount = 2,
  ): Promise<string> {
    const paper = await this.call<{ id: string }>("POST", "/api/content/v1/papers", { title });
    await this.call("PUT", `/api/content/v1/papers/${paper.id}`, {
      title,
      sections: sections.map((s) => ({
        title: s.title,
        marks_correct: s.correct,
        marks_wrong: s.wrong,
        shuffle_questions: false,
        shuffle_options: true,
        question_ids: s.questions,
      })),
    });
    await this.call("POST", `/api/content/v1/papers/${paper.id}/publish`, { set_count: setCount });
    return paper.id;
  }

  async exam(title: string, paperId: string, durationMinutes = 30): Promise<string> {
    const now = Date.now();
    const exam = await this.call<{ id: string }>("POST", "/api/exam/v1/exams", {
      title,
      paper_id: paperId,
      window_start: new Date(now - 60_000).toISOString(),
      window_end: new Date(now + 3 * 3600_000).toISOString(),
      duration_minutes: durationMinutes,
    });
    return exam.id;
  }

  async candidates(count: number, prefix: string): Promise<Candidate[]> {
    const rows = Array.from({ length: count }, (_, i) => ({
      roll_number: `${prefix}-${String(i + 1).padStart(3, "0")}`.toUpperCase(),
      full_name: `E2E Candidate ${String(i + 1)}`,
    }));
    const result = await this.call<{
      created: { id: string; roll_number: string; password: string }[];
    }>("POST", "/api/identity/v1/users/import", { candidates: rows });
    return result.created.map((c) => ({ id: c.id, roll: c.roll_number, password: c.password }));
  }

  async enrol(examId: string, userIds: string[]): Promise<void> {
    await this.call("POST", `/api/exam/v1/exams/${examId}/enrolments`, { user_ids: userIds });
  }
}

/** A fresh exam for one candidate: three questions in two sections, 10 marks in all. */
export async function seedExam(
  api: Api,
  label: string,
): Promise<{ examId: string; title: string; candidate: Candidate }> {
  const run = `${label}-${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;
  const q1 = await api.approvedQuestion({
    text: `What is 2 + 2? (${run})`,
    options: ["3", "4", "5", "22"],
    correct: [1],
  });
  const q2 = await api.approvedQuestion({
    text: `Which numbers are prime? (${run})`,
    type: "multiple",
    options: ["2", "3", "4", "9"],
    correct: [0, 1],
  });
  const q3 = await api.approvedQuestion({
    text: `ଜଳର ରାସାୟନିକ ସଂକେତ କ'ଣ? (${run}) `,
    latex: "\\ce{H2O}",
    locale: "or",
    options: ["H2O", "CO2", "NaCl", "O2"],
    correct: [0],
  });
  const paperId = await api.publishedPaper(`Paper ${run}`, [
    { title: "Mathematics", correct: "4", wrong: "1", questions: [q1, q2] },
    { title: "Chemistry", correct: "2", wrong: "0", questions: [q3] },
  ]);
  const title = `Exam ${run}`;
  const examId = await api.exam(title, paperId);
  const [candidate] = await api.candidates(1, run.replace(/[^A-Za-z0-9]/g, "").slice(-20));
  if (!candidate) throw new Error("no candidate created");
  await api.enrol(examId, [candidate.id]);
  return { examId, title, candidate };
}
