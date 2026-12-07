import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { Link, useParams } from "react-router";

import { ApiError, apiFetch, RESULTS_API } from "../shared/api";
import type { MyResult } from "../shared/types";
import { Card, ErrorNotice, Loading, Notice, PageHeader } from "../shared/ui";

export function ResultPage() {
  const { examId = "" } = useParams();
  const { t } = useTranslation();
  const result = useQuery({
    queryKey: ["my-result", examId],
    queryFn: () => apiFetch<MyResult>(`${RESULTS_API}/me/results/${examId}`),
    retry: false,
    // Scoring runs in the background just after submission; check back until it's there.
    refetchInterval: (q) => (q.state.data ? false : 5_000),
  });

  const notReady = result.error instanceof ApiError && result.error.status === 404;
  return (
    <>
      <PageHeader title={t("result.title")} />
      {result.isPending && <Loading />}
      {notReady && <Notice>{t("result.notReady")}</Notice>}
      {result.isError && !notReady && <ErrorNotice error={result.error} />}
      {result.data && (
        <Card className="flex flex-col gap-4">
          <p className="text-3xl font-semibold" data-testid="score">
            {t("result.score", { score: result.data.score, max: result.data.max_score })}
          </p>
          {result.data.status === "review" && (
            <Notice tone="warning">{t("result.underReview")}</Notice>
          )}
          <table className="w-full text-sm">
            <caption className="sr-only">{t("result.bySection")}</caption>
            <thead>
              <tr className="border-b text-start">
                <th className="py-1 text-start">{t("result.section")}</th>
                <th className="text-end">{t("result.correct")}</th>
                <th className="text-end">{t("result.wrong")}</th>
                <th className="text-end">{t("result.unanswered")}</th>
                <th className="text-end">{t("result.marks")}</th>
              </tr>
            </thead>
            <tbody>
              {result.data.section_scores.map((s) => (
                <tr key={s.section_id} className="border-b border-slate-100">
                  <td className="py-1">{s.title}</td>
                  <td className="text-end">{s.correct}</td>
                  <td className="text-end">{s.wrong}</td>
                  <td className="text-end">{s.unanswered}</td>
                  <td className="text-end">
                    {s.score} / {s.max_score}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}
      <Link to="/" className="mt-4 inline-block text-blue-900 underline">
        {t("exam.backToExams")}
      </Link>
    </>
  );
}
