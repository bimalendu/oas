import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, Navigate, useParams } from "react-router";

import { LanguageToggle } from "../app/LanguageToggle";
import { ApiError, apiFetch, EXAM_API, isNetworkError } from "../shared/api";
import { fetchMe } from "../shared/me";
import type { Bundle, MyExam } from "../shared/types";
import { Button, Card, ErrorNotice, formatDateTime, Loading, Notice } from "../shared/ui";
import { prefetchBundle } from "./crypto";
import { findSession, type LocalAnswer, type LocalSession } from "./db";
import { rememberedUser } from "./device";
import { ExamRunner } from "./ExamRunner";
import { loadAnswers, openBundle, startSession } from "./session";

type Blocked =
  "exam_not_open" | "exam_closed" | "not_enrolled" | "offline" | "device_approval_required";

type Phase =
  | { kind: "loading" }
  | { kind: "lobby"; exam: MyExam; userId: string }
  | { kind: "blocked"; reason: Blocked; exam?: MyExam; userId?: string }
  | { kind: "submitted" }
  | { kind: "error"; error: unknown }
  | {
      kind: "running";
      session: LocalSession;
      bundle: Bundle;
      answers: LocalAnswer[];
      resumed: boolean;
    };

const APPROVAL_POLL_MS = 10_000;

function requestFullscreen(): void {
  // Must run inside the click; not every device supports it (iOS Safari doesn't).
  document.documentElement.requestFullscreen().catch(() => undefined);
}

async function currentUserId(): Promise<string | null> {
  if (navigator.onLine) {
    try {
      return (await fetchMe()).id;
    } catch (error) {
      if (!isNetworkError(error)) throw error;
    }
  }
  return rememberedUser();
}

export function ExamPage() {
  const { examId = "" } = useParams();
  const { t, i18n } = useTranslation();
  const [phase, setPhase] = useState<Phase>({ kind: "loading" });
  const [starting, setStarting] = useState(false);

  const run = useCallback(async (session: LocalSession, resumed: boolean) => {
    const [bundle, answers] = await Promise.all([
      openBundle(session),
      loadAnswers(session.sessionId),
    ]);
    setPhase({ kind: "running", session, bundle, answers, resumed });
  }, []);

  // Resume from this device if the exam was started here (works offline); else go online.
  useEffect(() => {
    const controller = new AbortController();
    const gone = () => controller.signal.aborted;
    void (async () => {
      try {
        const userId = await currentUserId();
        const local = userId ? await findSession(examId, userId) : undefined;
        if (local) {
          if (!gone()) await run(local, true);
          return;
        }
        if (!userId) throw new TypeError("offline");
        const exams = await apiFetch<MyExam[]>(`${EXAM_API}/me/exams`);
        const exam = exams.find((e) => e.exam_id === examId);
        if (gone()) return;
        if (!exam) setPhase({ kind: "blocked", reason: "not_enrolled" });
        else if (exam.session?.status === "submitted") setPhase({ kind: "submitted" });
        else {
          setPhase({ kind: "lobby", exam, userId });
          prefetchBundle(exam.bundle_url, exam.bundle_sha256).catch(() => undefined);
        }
      } catch (error) {
        if (gone()) return;
        setPhase(
          isNetworkError(error) ? { kind: "blocked", reason: "offline" } : { kind: "error", error },
        );
      }
    })();
    return () => {
      controller.abort();
    };
  }, [examId, run]);

  const begin = useCallback(
    async (exam: MyExam, userId: string) => {
      setStarting(true);
      try {
        await run(await startSession(exam.exam_id, userId), false);
      } catch (error) {
        if (error instanceof ApiError && error.code === "already_submitted") {
          setPhase({ kind: "submitted" });
        } else if (
          error instanceof ApiError &&
          (error.code === "exam_not_open" ||
            error.code === "exam_closed" ||
            error.code === "device_approval_required")
        ) {
          setPhase({ kind: "blocked", reason: error.code, exam, userId });
        } else if (isNetworkError(error)) {
          setPhase({ kind: "blocked", reason: "offline", exam, userId });
        } else {
          setPhase({ kind: "error", error });
        }
      } finally {
        setStarting(false);
      }
    },
    [run],
  );

  // While an invigilator approves the new device, keep asking.
  useEffect(() => {
    if (phase.kind !== "blocked" || phase.reason !== "device_approval_required") return;
    const { exam, userId } = phase;
    if (!exam || !userId) return;
    const id = setInterval(() => {
      void begin(exam, userId);
    }, APPROVAL_POLL_MS);
    return () => {
      clearInterval(id);
    };
  }, [phase, begin]);

  if (phase.kind === "running") {
    return (
      <ExamRunner
        key={phase.session.sessionId}
        initialSession={phase.session}
        bundle={phase.bundle}
        initialAnswers={phase.answers}
        resumed={phase.resumed}
      />
    );
  }
  if (phase.kind === "submitted") return <Navigate to={`/results/${examId}`} replace />;

  return (
    <main className="mx-auto w-full max-w-xl p-4">
      <div className="flex justify-end">
        <LanguageToggle />
      </div>
      {phase.kind === "loading" && <Loading />}
      {phase.kind === "error" && <ErrorNotice error={phase.error} />}
      {phase.kind === "blocked" && (
        <Card className="mt-8 flex flex-col gap-3">
          <Notice tone="warning">{t(`exam.blocked.${phase.reason}`)}</Notice>
          {phase.reason === "device_approval_required" && (
            <p className="text-sm text-slate-600">{t("exam.approvalPolling")}</p>
          )}
          {phase.reason === "offline" && (
            <Button
              onPress={() => {
                window.location.reload();
              }}
            >
              {t("exam.tryAgain")}
            </Button>
          )}
          <Link to="/" className="text-blue-900 underline">
            {t("exam.backToExams")}
          </Link>
        </Card>
      )}
      {phase.kind === "lobby" && (
        <Card className="mt-8 flex flex-col gap-4">
          <h1 className="text-2xl font-semibold">{phase.exam.title}</h1>
          <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
            <dt className="text-slate-600">{t("exam.duration")}</dt>
            <dd>{t("exam.minutes", { count: Math.round(phase.exam.duration_seconds / 60) })}</dd>
            <dt className="text-slate-600">{t("exam.totalMarks")}</dt>
            <dd>{phase.exam.total_marks}</dd>
            <dt className="text-slate-600">{t("exam.closes")}</dt>
            <dd>{formatDateTime(phase.exam.window_end, i18n.language)}</dd>
          </dl>
          <ul className="list-disc ps-5 text-sm text-slate-700">
            <li>{t("exam.rule.autosave")}</li>
            <li>{t("exam.rule.offline")}</li>
            <li>{t("exam.rule.timer")}</li>
            {phase.exam.rules.integrity_log && <li>{t("exam.rule.integrity")}</li>}
          </ul>
          <Button
            variant="primary"
            isPending={starting}
            onPress={() => {
              requestFullscreen();
              void begin(phase.exam, phase.userId);
            }}
          >
            {phase.exam.session ? t("exam.resume") : t("exam.start")}
          </Button>
        </Card>
      )}
    </main>
  );
}
