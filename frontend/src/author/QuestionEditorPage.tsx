import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { useNavigate, useParams } from "react-router";

import { apiFetch, CONTENT_API } from "../shared/api";
import { emptyDoc, hasContent } from "../shared/richtext/walk";
import {
  OPTION_KEYS,
  type Locale,
  type PMNode,
  type QuestionType,
  type Subject,
} from "../shared/types";
import {
  Badge,
  Button,
  Card,
  Checkbox,
  ErrorNotice,
  Field,
  inputClass,
  Loading,
  Notice,
  PageHeader,
} from "../shared/ui";
import { RichEditor } from "./editor/RichEditor";
import { STATUS_TONE } from "./QuestionsPage";
import type { Question, QuestionInput } from "./types";

interface Draft {
  subject_id: string;
  type: QuestionType;
  locale: Locale;
  difficulty: string;
  tags: string;
  body: PMNode;
  options: { id: string; body: PMNode; correct: boolean }[];
}

function blankDraft(): Draft {
  return {
    subject_id: "",
    type: "single",
    locale: "en",
    difficulty: "",
    tags: "",
    body: emptyDoc(),
    options: Array.from({ length: 4 }, () => ({
      id: crypto.randomUUID(),
      body: emptyDoc(),
      correct: false,
    })),
  };
}

function draftOf(q: Question): Draft {
  return {
    subject_id: q.subject_id ?? "",
    type: q.type,
    locale: q.locale,
    difficulty: q.difficulty === null ? "" : String(q.difficulty),
    tags: q.tags.join(", "),
    body: q.body,
    options: q.options.map((o) => ({
      id: crypto.randomUUID(),
      body: o.body,
      correct: q.correct_keys.includes(o.key),
    })),
  };
}

function toInput(d: Draft): QuestionInput {
  return {
    subject_id: d.subject_id || null,
    type: d.type,
    locale: d.locale,
    difficulty: d.difficulty ? Number(d.difficulty) : null,
    tags: d.tags
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean),
    body: d.body,
    // Keys are positional: A, B, C… in the order shown.
    options: d.options.map((o, i) => ({ key: OPTION_KEYS[i] ?? "A", body: o.body })),
    correct_keys: d.options.flatMap((o, i) => (o.correct ? [OPTION_KEYS[i] ?? "A"] : [])),
  };
}

function problems(d: Draft): string[] {
  const out: string[] = [];
  if (!hasContent(d.body)) out.push("questionEditor.problem.body");
  if (d.options.some((o) => !hasContent(o.body))) out.push("questionEditor.problem.options");
  const correct = d.options.filter((o) => o.correct).length;
  if (d.type === "single" && correct !== 1) out.push("questionEditor.problem.single");
  if (d.type === "multiple" && correct < 1) out.push("questionEditor.problem.multiple");
  return out;
}

function Editor({ question }: { question: Question | null }) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [draft, setDraft] = useState<Draft>(() => (question ? draftOf(question) : blankDraft()));
  const [dirty, setDirty] = useState(false);
  const [showProblems, setShowProblems] = useState(false);
  const subjects = useQuery({
    queryKey: ["subjects"],
    queryFn: () => apiFetch<Subject[]>(`${CONTENT_API}/subjects`),
  });
  const [newSubject, setNewSubject] = useState("");

  const update = (patch: Partial<Draft>) => {
    setDraft((d) => ({ ...d, ...patch }));
    setDirty(true);
  };
  const updateOption = (id: string, patch: Partial<Draft["options"][number]>) => {
    setDraft((d) => ({
      ...d,
      options: d.options.map((o) =>
        o.id === id
          ? { ...o, ...patch }
          : patch.correct && d.type === "single"
            ? { ...o, correct: false }
            : o,
      ),
    }));
    setDirty(true);
  };

  const save = useMutation({
    mutationFn: () =>
      question
        ? apiFetch<Question>(`${CONTENT_API}/questions/${question.id}`, {
            method: "PUT",
            body: toInput(draft),
          })
        : apiFetch<Question>(`${CONTENT_API}/questions`, { method: "POST", body: toInput(draft) }),
    onSuccess: (saved) => {
      setDirty(false);
      queryClient.setQueryData(["question", saved.id], saved);
      void queryClient.invalidateQueries({ queryKey: ["questions"] });
      if (!question) void navigate(`/questions/${saved.id}`, { replace: true });
    },
  });
  const submit = useMutation({
    mutationFn: () =>
      apiFetch<Question>(`${CONTENT_API}/questions/${question?.id ?? ""}/submit`, {
        method: "POST",
      }),
    onSuccess: (saved) => {
      queryClient.setQueryData(["question", saved.id], saved);
      void queryClient.invalidateQueries({ queryKey: ["questions"] });
    },
  });
  const addSubject = useMutation({
    mutationFn: (name: string) =>
      apiFetch<Subject>(`${CONTENT_API}/subjects`, { method: "POST", body: { name } }),
    onSuccess: (s) => {
      void queryClient.invalidateQueries({ queryKey: ["subjects"] });
      update({ subject_id: s.id });
      setNewSubject("");
    },
  });

  const issues = problems(draft);
  const status = question?.status;

  return (
    <div className="flex flex-col gap-4">
      <PageHeader
        title={question ? t("questionEditor.editTitle") : t("questionEditor.newTitle")}
        actions={
          <>
            {status && (
              <Badge tone={STATUS_TONE[status]}>{t(`questions.statuses.${status}`)}</Badge>
            )}
            {question && (
              <span className="text-sm text-slate-600">
                {t("questionEditor.version", { version: question.version })}
              </span>
            )}
          </>
        }
      />
      {question?.review_note && status === "draft" && (
        <Notice tone="warning">
          {t("questionEditor.returned", { note: question.review_note })}
        </Notice>
      )}
      {status === "approved" && <Notice>{t("questionEditor.approvedEditNote")}</Notice>}

      <Card className="grid gap-4 sm:grid-cols-2">
        <label className="flex flex-col gap-1 text-sm font-medium text-slate-700">
          {t("questionEditor.subject")}
          <select
            className={inputClass}
            value={draft.subject_id}
            onChange={(e) => {
              update({ subject_id: e.target.value });
            }}
          >
            <option value="">{t("questionEditor.noSubject")}</option>
            {subjects.data?.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
          </select>
        </label>
        <div className="flex items-end gap-2">
          <Field
            label={t("questionEditor.newSubject")}
            value={newSubject}
            onChange={setNewSubject}
            className="flex-1"
          />
          <Button
            isDisabled={!newSubject.trim()}
            isPending={addSubject.isPending}
            onPress={() => {
              addSubject.mutate(newSubject.trim());
            }}
          >
            {t("questionEditor.addSubject")}
          </Button>
        </div>
        <label className="flex flex-col gap-1 text-sm font-medium text-slate-700">
          {t("questionEditor.type")}
          <select
            className={inputClass}
            value={draft.type}
            onChange={(e) => {
              const type = e.target.value as QuestionType;
              update({
                type,
                options:
                  type === "single"
                    ? draft.options.map((o) => ({ ...o, correct: false }))
                    : draft.options,
              });
            }}
          >
            <option value="single">{t("questions.types.single")}</option>
            <option value="multiple">{t("questions.types.multiple")}</option>
          </select>
        </label>
        <label className="flex flex-col gap-1 text-sm font-medium text-slate-700">
          {t("questionEditor.language")}
          <select
            className={inputClass}
            value={draft.locale}
            onChange={(e) => {
              update({ locale: e.target.value as Locale });
            }}
          >
            <option value="en">English</option>
            <option value="or">ଓଡ଼ିଆ</option>
          </select>
        </label>
        <label className="flex flex-col gap-1 text-sm font-medium text-slate-700">
          {t("questionEditor.difficulty")}
          <select
            className={inputClass}
            value={draft.difficulty}
            onChange={(e) => {
              update({ difficulty: e.target.value });
            }}
          >
            <option value="">—</option>
            {[1, 2, 3, 4, 5].map((n) => (
              <option key={n} value={String(n)}>
                {n}
              </option>
            ))}
          </select>
        </label>
        <Field
          label={t("questionEditor.tags")}
          description={t("questionEditor.tagsHelp")}
          value={draft.tags}
          onChange={(v) => {
            update({ tags: v });
          }}
        />
      </Card>

      <Card className="flex flex-col gap-2">
        <h2 className="font-semibold">{t("questionEditor.question")}</h2>
        <RichEditor
          label={t("questionEditor.question")}
          initial={draft.body}
          lang={draft.locale}
          onChange={(body) => {
            update({ body });
          }}
        />
      </Card>

      <Card className="flex flex-col gap-3">
        <h2 className="font-semibold">{t("questionEditor.options")}</h2>
        <p className="text-sm text-slate-600">
          {draft.type === "single" ? t("questionEditor.markOne") : t("questionEditor.markAll")}
        </p>
        {draft.options.map((option, i) => {
          const letter = OPTION_KEYS[i] ?? "?";
          return (
            <div
              key={option.id}
              className="flex flex-col gap-2 rounded-md border border-slate-200 p-3"
            >
              <div className="flex items-center justify-between gap-2">
                <Checkbox
                  isSelected={option.correct}
                  onChange={(correct) => {
                    updateOption(option.id, { correct });
                  }}
                >
                  {t("questionEditor.correctOption", { letter })}
                </Checkbox>
                <Button
                  size="sm"
                  variant="ghost"
                  isDisabled={draft.options.length <= 2}
                  onPress={() => {
                    update({ options: draft.options.filter((o) => o.id !== option.id) });
                  }}
                >
                  {t("questionEditor.removeOption", { letter })}
                </Button>
              </div>
              <RichEditor
                label={t("questionEditor.optionLabel", { letter })}
                initial={option.body}
                lang={draft.locale}
                compact
                onChange={(body) => {
                  updateOption(option.id, { body });
                }}
              />
            </div>
          );
        })}
        <Button
          className="self-start"
          isDisabled={draft.options.length >= OPTION_KEYS.length}
          onPress={() => {
            update({
              options: [
                ...draft.options,
                { id: crypto.randomUUID(), body: emptyDoc(), correct: false },
              ],
            });
          }}
        >
          {t("questionEditor.addOption")}
        </Button>
      </Card>

      {showProblems && issues.length > 0 && (
        <div role="alert" className="rounded-md bg-red-50 p-3 text-sm text-red-800">
          <ul className="list-disc ps-5">
            {issues.map((p) => (
              <li key={p}>{t(p)}</li>
            ))}
          </ul>
        </div>
      )}
      {save.isError && <ErrorNotice error={save.error} />}
      {submit.isError && <ErrorNotice error={submit.error} />}
      {save.isSuccess && !dirty && <Notice tone="success">{t("questionEditor.saved")}</Notice>}

      <div className="flex flex-wrap gap-2">
        <Button
          variant="primary"
          isPending={save.isPending}
          onPress={() => {
            setShowProblems(true);
            if (issues.length === 0) save.mutate();
          }}
        >
          {t("questionEditor.save")}
        </Button>
        {question && status === "draft" && (
          <Button
            isDisabled={dirty}
            isPending={submit.isPending}
            onPress={() => {
              submit.mutate();
            }}
          >
            {t("questionEditor.submitForReview")}
          </Button>
        )}
        <Button
          variant="ghost"
          onPress={() => {
            void navigate("/questions");
          }}
        >
          {t("questionEditor.back")}
        </Button>
      </div>
    </div>
  );
}

export function QuestionEditorPage() {
  const { questionId } = useParams();
  const question = useQuery({
    queryKey: ["question", questionId],
    queryFn: () => apiFetch<Question>(`${CONTENT_API}/questions/${questionId ?? ""}`),
    enabled: questionId !== undefined,
    staleTime: Infinity,
  });
  if (questionId === undefined) return <Editor key="new" question={null} />;
  if (question.isPending) return <Loading />;
  if (question.isError) return <ErrorNotice error={question.error} />;
  // Remount on each saved version so the editors start from what the server holds.
  return (
    <Editor
      key={`${question.data.id}:${String(question.data.version)}:${question.data.status}`}
      question={question.data}
    />
  );
}
