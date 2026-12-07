import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Form } from "react-aria-components";
import { useTranslation } from "react-i18next";
import { Link, useNavigate } from "react-router";

import { apiFetch, CONTENT_API, EXAM_API } from "../shared/api";
import { formText } from "../shared/hooks";
import type { Exam, ExamRules, PaperSummary } from "../shared/types";
import {
  Button,
  Card,
  Checkbox,
  ErrorNotice,
  Field,
  formatDateTime,
  inputClass,
  Loading,
  Modal,
  PageHeader,
} from "../shared/ui";

/** A value for <input type="datetime-local">, in the device's time zone. */
function localInput(date: Date): string {
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${String(date.getFullYear())}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

const RULES: (keyof ExamRules)[] = [
  "offline_time_counts",
  "integrity_log",
  "device_switch_requires_approval",
  "show_results",
];

function NewExam({ onClose }: { onClose: () => void }) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const papers = useQuery({
    queryKey: ["papers"],
    queryFn: () => apiFetch<PaperSummary[]>(`${CONTENT_API}/papers`),
  });
  const published = papers.data?.filter((p) => p.status === "published") ?? [];
  const now = new Date();
  now.setSeconds(0, 0);
  const [start, setStart] = useState(localInput(now));
  const [end, setEnd] = useState(localInput(new Date(now.getTime() + 3 * 3600_000)));
  const [rules, setRules] = useState<ExamRules>({
    offline_time_counts: true,
    integrity_log: true,
    device_switch_requires_approval: true,
    show_results: true,
  });
  const create = useMutation({
    mutationFn: (body: Record<string, unknown>) =>
      apiFetch<Exam>(`${EXAM_API}/exams`, { method: "POST", body }),
    onSuccess: (exam) => {
      void queryClient.invalidateQueries({ queryKey: ["exams"] });
      void navigate(`/admin/exams/${exam.id}`);
    },
  });

  return (
    <Modal
      isOpen
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      title={t("exams.new")}
      wide
    >
      <Form
        className="grid gap-3 sm:grid-cols-2"
        onSubmit={(e) => {
          e.preventDefault();
          const data = new FormData(e.currentTarget);
          create.mutate({
            title: formText(data, "title"),
            paper_id: formText(data, "paper_id"),
            window_start: new Date(start).toISOString(),
            window_end: new Date(end).toISOString(),
            duration_minutes: Number(data.get("duration")),
            offline_grace_minutes: Number(data.get("grace")),
            rules,
          });
        }}
      >
        <Field name="title" label={t("exams.examTitle")} isRequired className="sm:col-span-2" />
        <label className="flex flex-col gap-1 text-sm font-medium text-slate-700 sm:col-span-2">
          {t("exams.paper")}
          <select name="paper_id" required className={inputClass}>
            {published.map((p) => (
              <option key={p.id} value={p.id}>
                {t("exams.paperOption", {
                  title: p.title,
                  count: p.question_count,
                  marks: p.total_marks,
                })}
              </option>
            ))}
          </select>
          {papers.data && published.length === 0 && (
            <span className="text-sm font-normal text-red-800">{t("exams.noPublished")}</span>
          )}
        </label>
        <label className="flex flex-col gap-1 text-sm font-medium text-slate-700">
          {t("exams.opens")}
          <input
            type="datetime-local"
            required
            className={inputClass}
            value={start}
            onChange={(e) => {
              setStart(e.target.value);
            }}
          />
        </label>
        <label className="flex flex-col gap-1 text-sm font-medium text-slate-700">
          {t("exams.closes")}
          <input
            type="datetime-local"
            required
            className={inputClass}
            value={end}
            onChange={(e) => {
              setEnd(e.target.value);
            }}
          />
        </label>
        <Field
          name="duration"
          type="number"
          label={t("exams.durationMinutes")}
          defaultValue="60"
          isRequired
        />
        <Field
          name="grace"
          type="number"
          label={t("exams.graceMinutes")}
          description={t("exams.graceHelp")}
          defaultValue="5"
          isRequired
        />
        <fieldset className="flex flex-col gap-2 sm:col-span-2">
          <legend className="mb-1 text-sm font-medium text-slate-700">{t("exams.rules")}</legend>
          {RULES.map((rule) => (
            <Checkbox
              key={rule}
              isSelected={rules[rule]}
              onChange={(on) => {
                setRules((r) => ({ ...r, [rule]: on }));
              }}
            >
              {t(`exams.rule.${rule}`)}
            </Checkbox>
          ))}
        </fieldset>
        {create.isError && (
          <div className="sm:col-span-2">
            <ErrorNotice error={create.error} />
          </div>
        )}
        <div className="flex justify-end gap-2 sm:col-span-2">
          <Button onPress={onClose}>{t("cancel")}</Button>
          <Button
            type="submit"
            variant="primary"
            isDisabled={published.length === 0}
            isPending={create.isPending}
          >
            {t("exams.create")}
          </Button>
        </div>
      </Form>
    </Modal>
  );
}

export function ExamsPage() {
  const { t, i18n } = useTranslation();
  const [creating, setCreating] = useState(false);
  const exams = useQuery({
    queryKey: ["exams"],
    queryFn: () => apiFetch<Exam[]>(`${EXAM_API}/exams`),
  });
  return (
    <>
      <PageHeader
        title={t("exams.title")}
        actions={
          <Button
            variant="primary"
            onPress={() => {
              setCreating(true);
            }}
          >
            {t("exams.new")}
          </Button>
        }
      />
      {exams.isPending && <Loading />}
      {exams.isError && <ErrorNotice error={exams.error} />}
      {exams.data?.length === 0 && <p className="text-slate-600">{t("exams.none")}</p>}
      <ul className="flex flex-col gap-3">
        {exams.data?.map((exam) => (
          <li key={exam.id}>
            <Card className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <Link
                  to={`/admin/exams/${exam.id}`}
                  className="text-lg font-semibold text-blue-900 underline"
                >
                  {exam.title}
                </Link>
                <p className="text-sm text-slate-600">
                  {formatDateTime(exam.window_start, i18n.language)} –{" "}
                  {formatDateTime(exam.window_end, i18n.language)}
                </p>
              </div>
              <p className="text-sm text-slate-700">
                {t("exams.countsLine", {
                  enrolled: exam.counts.enrolled,
                  started: exam.counts.started,
                  submitted: exam.counts.submitted,
                })}
              </p>
            </Card>
          </li>
        ))}
      </ul>
      {creating && (
        <NewExam
          onClose={() => {
            setCreating(false);
          }}
        />
      )}
    </>
  );
}
