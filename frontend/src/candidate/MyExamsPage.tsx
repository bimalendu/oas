import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import { apiFetch, EXAM_API } from "../shared/api";
import { useNow } from "../shared/hooks";
import type { MyExam } from "../shared/types";
import { Badge, Card, ErrorNotice, formatDateTime, Loading, PageHeader } from "../shared/ui";
import { prefetchBundle } from "./crypto";

type ExamState = "upcoming" | "open" | "inProgress" | "submitted" | "closed";

function stateOf(exam: MyExam, now: number): ExamState {
  if (exam.session?.status === "submitted") return "submitted";
  if (exam.session) return "inProgress";
  if (now < Date.parse(exam.window_start)) return "upcoming";
  if (now >= Date.parse(exam.window_end)) return "closed";
  return "open";
}

const TONES = {
  upcoming: "slate",
  open: "green",
  inProgress: "amber",
  submitted: "blue",
  closed: "slate",
} as const;

export function MyExamsPage() {
  const { t, i18n } = useTranslation();
  const exams = useQuery({
    queryKey: ["my-exams"],
    queryFn: () => apiFetch<MyExam[]>(`${EXAM_API}/me/exams`),
    refetchInterval: 60_000,
  });
  const [ready, setReady] = useState<Set<string>>(new Set());
  const now = useNow(30_000);

  // Download each paper (still encrypted) ahead of time, so the start needs no bandwidth.
  useEffect(() => {
    for (const exam of exams.data ?? []) {
      if (exam.session?.status === "submitted") continue;
      prefetchBundle(exam.bundle_url, exam.bundle_sha256).then(
        () => {
          setReady((prev) => (prev.has(exam.exam_id) ? prev : new Set(prev).add(exam.exam_id)));
        },
        () => undefined,
      );
    }
  }, [exams.data]);

  if (exams.isPending) return <Loading />;
  if (exams.isError) return <ErrorNotice error={exams.error} />;
  return (
    <>
      <PageHeader title={t("myExams.title")} />
      {exams.data.length === 0 && <p className="text-slate-600">{t("myExams.none")}</p>}
      <ul className="flex flex-col gap-3">
        {exams.data.map((exam) => {
          const state = stateOf(exam, now);
          return (
            <li key={exam.exam_id}>
              <Card className="flex flex-col gap-2">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h2 className="text-lg font-semibold">{exam.title}</h2>
                  <Badge tone={TONES[state]}>{t(`myExams.state.${state}`)}</Badge>
                </div>
                <p className="text-sm text-slate-600">
                  {t("myExams.window", {
                    start: formatDateTime(exam.window_start, i18n.language),
                    end: formatDateTime(exam.window_end, i18n.language),
                  })}{" "}
                  · {t("exam.minutes", { count: Math.round(exam.duration_seconds / 60) })}
                </p>
                {ready.has(exam.exam_id) && state !== "submitted" && (
                  <p className="text-xs text-green-800">{t("myExams.offlineReady")}</p>
                )}
                <div className="flex gap-2">
                  {(state === "open" || state === "inProgress") && (
                    <Link
                      to={`/exam/${exam.exam_id}`}
                      className="rounded-md bg-blue-900 px-4 py-2 font-medium text-white"
                    >
                      {state === "open" ? t("exam.start") : t("exam.resume")}
                    </Link>
                  )}
                  {state === "submitted" && (
                    <Link
                      to={`/results/${exam.exam_id}`}
                      className="rounded-md border border-slate-300 px-4 py-2"
                    >
                      {t("exam.viewResult")}
                    </Link>
                  )}
                </div>
              </Card>
            </li>
          );
        })}
      </ul>
    </>
  );
}
