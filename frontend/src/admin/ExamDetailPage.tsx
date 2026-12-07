import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useParams } from "react-router";

import { apiFetch, EXAM_API, query, RESULTS_API } from "../shared/api";
import type { Enrolment, Exam, ResultRow, User } from "../shared/types";
import {
  Badge,
  Button,
  Card,
  ErrorNotice,
  Field,
  formatDateTime,
  Loading,
  Notice,
  PageHeader,
} from "../shared/ui";
import { download, toCsv } from "./csv";
import { useUsers } from "./users";

const REFRESH_MS = 10_000;

function Stat({ label, value }: { label: string; value: number }) {
  return (
    <div className="rounded-lg border border-slate-200 bg-white p-3">
      <p className="text-2xl font-semibold tabular-nums">{value}</p>
      <p className="text-sm text-slate-600">{label}</p>
    </div>
  );
}

function Enrol({ examId, candidates }: { examId: string; candidates: User[] }) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [rolls, setRolls] = useState("");
  const [unknown, setUnknown] = useState<string[]>([]);
  const enrol = useMutation({
    mutationFn: (userIds: string[]) =>
      apiFetch<{ enrolled: number; already_enrolled: number }>(
        `${EXAM_API}/exams/${examId}/enrolments`,
        {
          method: "POST",
          body: { user_ids: userIds },
        },
      ),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["exam", examId] });
      void queryClient.invalidateQueries({ queryKey: ["enrolments", examId] });
      setRolls("");
    },
  });
  const byRoll = new Map(
    candidates.flatMap((c) => (c.roll_number ? [[c.roll_number, c.id] as const] : [])),
  );

  return (
    <Card className="flex flex-col gap-3">
      <h2 className="text-lg font-semibold">{t("examDetail.enrolTitle")}</h2>
      <Button
        className="self-start"
        isDisabled={candidates.length === 0}
        isPending={enrol.isPending && enrol.variables.length === candidates.length}
        onPress={() => {
          enrol.mutate(candidates.map((c) => c.id));
        }}
      >
        {t("examDetail.enrolAll", { count: candidates.length })}
      </Button>
      <Field
        label={t("examDetail.enrolRolls")}
        description={t("examDetail.enrolRollsHelp")}
        multiline
        value={rolls}
        onChange={setRolls}
        inputClassName="font-mono text-sm"
      />
      <Button
        className="self-start"
        isDisabled={!rolls.trim()}
        onPress={() => {
          const wanted = rolls
            .split(/[\s,]+/)
            .map((r) => r.trim().toUpperCase())
            .filter(Boolean);
          const missing = wanted.filter((r) => !byRoll.has(r));
          setUnknown(missing);
          const ids = wanted.flatMap((r) => byRoll.get(r) ?? []);
          if (ids.length > 0 && missing.length === 0) enrol.mutate(ids);
        }}
      >
        {t("examDetail.enrolListed")}
      </Button>
      {unknown.length > 0 && (
        <p role="alert" className="text-sm text-red-800">
          {t("examDetail.unknownRolls", { rolls: unknown.slice(0, 20).join(", ") })}
        </p>
      )}
      {enrol.isError && <ErrorNotice error={enrol.error} />}
      {enrol.isSuccess && (
        <Notice tone="success">
          {t("examDetail.enrolled", {
            enrolled: enrol.data.enrolled,
            already: enrol.data.already_enrolled,
          })}
        </Notice>
      )}
    </Card>
  );
}

export function ExamDetailPage() {
  const { examId = "" } = useParams();
  const { t, i18n } = useTranslation();
  const queryClient = useQueryClient();
  const exam = useQuery({
    queryKey: ["exam", examId],
    queryFn: () => apiFetch<Exam>(`${EXAM_API}/exams/${examId}`),
    refetchInterval: REFRESH_MS,
  });
  const enrolments = useQuery({
    queryKey: ["enrolments", examId],
    queryFn: () => apiFetch<Enrolment[]>(`${EXAM_API}/exams/${examId}/enrolments`),
    refetchInterval: REFRESH_MS,
  });
  const results = useQuery({
    queryKey: ["results", examId],
    queryFn: () =>
      apiFetch<{ items: ResultRow[] }>(
        `${RESULTS_API}/results${query({ exam_id: examId, limit: 1000 })}`,
      ),
    refetchInterval: REFRESH_MS,
  });
  const candidates = useUsers("candidate");
  const approve = useMutation({
    mutationFn: (sessionId: string) =>
      apiFetch<undefined>(`${EXAM_API}/sessions/${sessionId}/approve-device`, { method: "POST" }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["enrolments", examId] });
      void queryClient.invalidateQueries({ queryKey: ["exam", examId] });
    },
  });

  if (exam.isPending) return <Loading />;
  if (exam.isError) return <ErrorNotice error={exam.error} />;
  const people = new Map((candidates.data ?? []).map((u) => [u.id, u]));
  const scores = new Map((results.data?.items ?? []).map((r) => [r.user_id, r]));
  const c = exam.data.counts;

  const exportResults = () => {
    const rows = (enrolments.data ?? []).map((e) => {
      const person = people.get(e.user_id);
      const result = scores.get(e.user_id);
      return [
        person?.roll_number ?? "",
        person?.full_name ?? "",
        e.paper_set_label,
        e.session_status ?? "not_started",
        result?.score ?? "",
        result?.max_score ?? "",
        result?.status ?? "",
        e.review_reasons.join(" "),
      ];
    });
    download(
      `results-${exam.data.title.replace(/[^\w-]+/g, "_")}.csv`,
      toCsv([
        [
          "roll_number",
          "full_name",
          "set",
          "status",
          "score",
          "max_score",
          "result_status",
          "flags",
        ],
        ...rows,
      ]),
    );
  };

  return (
    <div className="flex flex-col gap-4">
      <PageHeader
        title={exam.data.title}
        actions={
          <Button isDisabled={!enrolments.data} onPress={exportResults}>
            {t("examDetail.export")}
          </Button>
        }
      />
      <p className="text-sm text-slate-600">
        {formatDateTime(exam.data.window_start, i18n.language)} –{" "}
        {formatDateTime(exam.data.window_end, i18n.language)} ·{" "}
        {t("exam.minutes", { count: Math.round(exam.data.duration_seconds / 60) })} ·{" "}
        {t("examDetail.sets", { sets: exam.data.sets.map((s) => s.label).join(", ") })}
      </p>
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
        <Stat label={t("examDetail.enrolledStat")} value={c.enrolled} />
        <Stat label={t("examDetail.startedStat")} value={c.started} />
        <Stat label={t("examDetail.submittedStat")} value={c.submitted} />
        <Stat label={t("examDetail.reviewStat")} value={c.needs_review} />
        <Stat label={t("examDetail.approvalStat")} value={c.pending_device_approvals} />
      </div>

      {candidates.data && <Enrol examId={examId} candidates={candidates.data} />}

      <Card className="flex flex-col gap-2">
        <h2 className="text-lg font-semibold">{t("examDetail.candidates")}</h2>
        {enrolments.isError && <ErrorNotice error={enrolments.error} />}
        {approve.isError && <ErrorNotice error={approve.error} />}
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <caption className="sr-only">{t("examDetail.candidates")}</caption>
            <thead>
              <tr className="border-b">
                <th className="py-1 text-start">{t("users.rollNumber")}</th>
                <th className="text-start">{t("users.fullName")}</th>
                <th className="text-start">{t("examDetail.set")}</th>
                <th className="text-start">{t("examDetail.status")}</th>
                <th className="text-start">{t("examDetail.flags")}</th>
                <th className="text-end">{t("examDetail.score")}</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {enrolments.data?.map((e) => {
                const person = people.get(e.user_id);
                const result = scores.get(e.user_id);
                const status = e.session_status ?? "not_started";
                return (
                  <tr key={e.user_id} className="border-b border-slate-100">
                    <td className="py-1 font-mono">{person?.roll_number ?? "—"}</td>
                    <td>{person?.full_name ?? "—"}</td>
                    <td>{e.paper_set_label}</td>
                    <td>
                      <Badge
                        tone={
                          status === "submitted" ? "blue" : status === "active" ? "amber" : "slate"
                        }
                      >
                        {t(`examDetail.statuses.${status}`)}
                      </Badge>
                      {e.submit_reason && e.submit_reason !== "candidate" && (
                        <span className="ms-1 text-xs text-slate-600">
                          ({t(`examDetail.reasons.${e.submit_reason}`)})
                        </span>
                      )}
                    </td>
                    <td>
                      {e.review_reasons.map((r) => (
                        <Badge key={r} tone="red">
                          {t(`examDetail.flag.${r}`, { defaultValue: r })}
                        </Badge>
                      ))}
                    </td>
                    <td className="text-end tabular-nums">
                      {result ? `${result.score} / ${result.max_score}` : "—"}
                    </td>
                    <td className="text-end">
                      {e.awaiting_device_approval && e.session_id && (
                        <Button
                          size="sm"
                          variant="primary"
                          isPending={approve.isPending && approve.variables === e.session_id}
                          onPress={() => {
                            if (e.session_id) approve.mutate(e.session_id);
                          }}
                        >
                          {t("examDetail.approveDevice")}
                        </Button>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </Card>
      <Link to="/admin/exams" className="text-blue-900 underline">
        {t("examDetail.back")}
      </Link>
    </div>
  );
}
