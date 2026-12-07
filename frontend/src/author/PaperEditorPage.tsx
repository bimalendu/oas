import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useParams } from "react-router";

import { apiFetch, CONTENT_API, query } from "../shared/api";
import type { Paper, QuestionSummary, SectionInput } from "../shared/types";
import {
  Badge,
  Button,
  Card,
  Checkbox,
  ErrorNotice,
  Field,
  inputClass,
  Loading,
  Modal,
  Notice,
  PageHeader,
} from "../shared/ui";
import type { QuestionList } from "./types";

interface SectionDraft extends Omit<SectionInput, "question_ids"> {
  key: string;
  questions: QuestionSummary[];
}

function draftOf(paper: Paper): SectionDraft[] {
  return paper.sections.map((s) => ({
    key: s.id,
    title: s.title,
    marks_correct: s.marks_correct,
    marks_wrong: s.marks_wrong,
    shuffle_questions: s.shuffle_questions,
    shuffle_options: s.shuffle_options,
    questions: s.questions,
  }));
}

function totalMarks(sections: SectionDraft[]): number {
  return sections.reduce((sum, s) => sum + (Number(s.marks_correct) || 0) * s.questions.length, 0);
}

function QuestionPicker({
  exclude,
  onClose,
  onAdd,
}: {
  exclude: Set<string>;
  onClose: () => void;
  onAdd: (questions: QuestionSummary[]) => void;
}) {
  const { t } = useTranslation();
  const [tag, setTag] = useState("");
  const [chosen, setChosen] = useState<Map<string, QuestionSummary>>(new Map());
  const list = useQuery({
    queryKey: ["questions", "approved", tag],
    queryFn: () =>
      apiFetch<QuestionList>(
        `${CONTENT_API}/questions${query({ status: "approved", tag: tag.trim().toLowerCase(), limit: 200 })}`,
      ),
  });
  const available = list.data?.items.filter((q) => !exclude.has(q.id)) ?? [];
  return (
    <Modal
      isOpen
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      title={t("paperEditor.pickTitle")}
      wide
    >
      <Field label={t("questions.tag")} value={tag} onChange={setTag} />
      {list.isPending && <Loading />}
      {list.isError && <ErrorNotice error={list.error} />}
      {list.data && available.length === 0 && (
        <p className="text-slate-600">{t("paperEditor.noApproved")}</p>
      )}
      <ul className="flex max-h-96 flex-col gap-1 overflow-auto">
        {available.map((q) => (
          <li key={q.id}>
            <Checkbox
              isSelected={chosen.has(q.id)}
              onChange={(on) => {
                setChosen((prev) => {
                  const next = new Map(prev);
                  if (on) next.set(q.id, q);
                  else next.delete(q.id);
                  return next;
                });
              }}
            >
              <span lang={q.locale} className="truncate">
                {q.preview || t("questions.untitled")}
              </span>
              <span className="ms-2 text-xs text-slate-500">{t(`questions.types.${q.type}`)}</span>
            </Checkbox>
          </li>
        ))}
      </ul>
      <div className="flex justify-end gap-2">
        <Button onPress={onClose}>{t("cancel")}</Button>
        <Button
          variant="primary"
          isDisabled={chosen.size === 0}
          onPress={() => {
            onAdd([...chosen.values()]);
          }}
        >
          {t("paperEditor.addChosen", { count: chosen.size })}
        </Button>
      </div>
    </Modal>
  );
}

function Builder({ paper }: { paper: Paper }) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [title, setTitle] = useState(paper.title);
  const [sections, setSections] = useState<SectionDraft[]>(() => draftOf(paper));
  const [dirty, setDirty] = useState(false);
  const [picking, setPicking] = useState<string | null>(null);
  const [setCount, setSetCount] = useState(2);
  const published = paper.status === "published";

  const change = (key: string, patch: Partial<SectionDraft>) => {
    setSections((all) => all.map((s) => (s.key === key ? { ...s, ...patch } : s)));
    setDirty(true);
  };
  const move = (key: string, from: number, to: number) => {
    setSections((all) =>
      all.map((s) => {
        if (s.key !== key || to < 0 || to >= s.questions.length) return s;
        const questions = [...s.questions];
        const [q] = questions.splice(from, 1);
        if (q) questions.splice(to, 0, q);
        return { ...s, questions };
      }),
    );
    setDirty(true);
  };

  const onSaved = (saved: Paper) => {
    queryClient.setQueryData(["paper", saved.id], saved);
    void queryClient.invalidateQueries({ queryKey: ["papers"] });
    setDirty(false);
  };
  const save = useMutation({
    mutationFn: () =>
      apiFetch<Paper>(`${CONTENT_API}/papers/${paper.id}`, {
        method: "PUT",
        body: {
          title: title.trim(),
          sections: sections.map((s) => ({
            title: s.title.trim(),
            marks_correct: s.marks_correct,
            marks_wrong: s.marks_wrong || "0",
            shuffle_questions: s.shuffle_questions,
            shuffle_options: s.shuffle_options,
            question_ids: s.questions.map((q) => q.id),
          })),
        },
      }),
    onSuccess: onSaved,
  });
  const publish = useMutation({
    mutationFn: () =>
      apiFetch<Paper>(`${CONTENT_API}/papers/${paper.id}/publish`, {
        method: "POST",
        body: { set_count: setCount },
      }),
    onSuccess: onSaved,
  });

  const used = new Set(sections.flatMap((s) => s.questions.map((q) => q.id)));
  const unapproved = sections.some((s) => s.questions.some((q) => q.status !== "approved"));

  return (
    <div className="flex flex-col gap-4">
      <PageHeader
        title={published ? paper.title : t("paperEditor.title")}
        actions={
          <Badge tone={published ? "green" : "slate"}>{t(`papers.status.${paper.status}`)}</Badge>
        }
      />
      {published ? (
        <Card className="flex flex-col gap-2">
          <Notice tone="success">{t("paperEditor.publishedNote")}</Notice>
          <ul className="text-sm">
            {paper.sets.map((s) => (
              <li key={s.id}>
                {t("paperEditor.setLine", { label: s.label, kb: Math.ceil(s.bundle_bytes / 1024) })}
              </li>
            ))}
          </ul>
        </Card>
      ) : (
        <Field
          label={t("paperEditor.paperTitle")}
          value={title}
          onChange={(v) => {
            setTitle(v);
            setDirty(true);
          }}
        />
      )}

      {sections.map((section, si) => (
        <Card key={section.key} className="flex flex-col gap-3">
          <div className="grid gap-3 sm:grid-cols-4">
            <Field
              label={t("paperEditor.sectionTitle", { number: si + 1 })}
              value={section.title}
              isReadOnly={published}
              onChange={(v) => {
                change(section.key, { title: v });
              }}
              className="sm:col-span-2"
            />
            <Field
              label={t("paperEditor.marksCorrect")}
              value={section.marks_correct}
              isReadOnly={published}
              inputProps={{ placeholder: "4" }}
              onChange={(v) => {
                change(section.key, { marks_correct: v });
              }}
            />
            <Field
              label={t("paperEditor.marksWrong")}
              description={t("paperEditor.marksWrongHelp")}
              value={section.marks_wrong}
              isReadOnly={published}
              inputProps={{ placeholder: "0" }}
              onChange={(v) => {
                change(section.key, { marks_wrong: v });
              }}
            />
          </div>
          <div className="flex flex-wrap gap-4">
            <Checkbox
              isSelected={section.shuffle_questions}
              isDisabled={published}
              onChange={(v) => {
                change(section.key, { shuffle_questions: v });
              }}
            >
              {t("paperEditor.shuffleQuestions")}
            </Checkbox>
            <Checkbox
              isSelected={section.shuffle_options}
              isDisabled={published}
              onChange={(v) => {
                change(section.key, { shuffle_options: v });
              }}
            >
              {t("paperEditor.shuffleOptions")}
            </Checkbox>
          </div>
          <ol className="flex flex-col divide-y divide-slate-100 rounded border border-slate-200">
            {section.questions.length === 0 && (
              <li className="p-2 text-sm text-slate-600">{t("paperEditor.empty")}</li>
            )}
            {section.questions.map((q, qi) => (
              <li key={q.id} className="flex flex-wrap items-center gap-2 p-2 text-sm">
                <span className="w-6 text-slate-500">{qi + 1}.</span>
                <span lang={q.locale} className="min-w-0 flex-1 truncate">
                  {q.preview || t("questions.untitled")}
                </span>
                {q.status !== "approved" && (
                  <Badge tone="red">{t(`questions.statuses.${q.status}`)}</Badge>
                )}
                {!published && (
                  <>
                    <Button
                      size="sm"
                      variant="ghost"
                      aria-label={t("paperEditor.moveUp")}
                      isDisabled={qi === 0}
                      onPress={() => {
                        move(section.key, qi, qi - 1);
                      }}
                    >
                      ↑
                    </Button>
                    <Button
                      size="sm"
                      variant="ghost"
                      aria-label={t("paperEditor.moveDown")}
                      isDisabled={qi === section.questions.length - 1}
                      onPress={() => {
                        move(section.key, qi, qi + 1);
                      }}
                    >
                      ↓
                    </Button>
                    <Button
                      size="sm"
                      variant="ghost"
                      onPress={() => {
                        change(section.key, {
                          questions: section.questions.filter((x) => x.id !== q.id),
                        });
                      }}
                    >
                      {t("paperEditor.remove")}
                    </Button>
                  </>
                )}
              </li>
            ))}
          </ol>
          {!published && (
            <div className="flex flex-wrap gap-2">
              <Button
                size="sm"
                onPress={() => {
                  setPicking(section.key);
                }}
              >
                {t("paperEditor.addQuestions")}
              </Button>
              <Button
                size="sm"
                variant="ghost"
                onPress={() => {
                  setSections((all) => all.filter((s) => s.key !== section.key));
                  setDirty(true);
                }}
              >
                {t("paperEditor.removeSection")}
              </Button>
            </div>
          )}
        </Card>
      ))}

      {!published && (
        <>
          <Button
            className="self-start"
            onPress={() => {
              setSections((all) => [
                ...all,
                {
                  key: crypto.randomUUID(),
                  title: t("paperEditor.defaultSection", { number: all.length + 1 }),
                  marks_correct: "1",
                  marks_wrong: "0",
                  shuffle_questions: false,
                  shuffle_options: false,
                  questions: [],
                },
              ]);
              setDirty(true);
            }}
          >
            {t("paperEditor.addSection")}
          </Button>
          <p className="text-sm text-slate-700">
            {t("paperEditor.total", { count: used.size, marks: totalMarks(sections) })}
          </p>
          {save.isError && <ErrorNotice error={save.error} />}
          {publish.isError && <ErrorNotice error={publish.error} />}
          <div className="flex flex-wrap items-end gap-3">
            <Button
              variant="primary"
              isPending={save.isPending}
              isDisabled={!dirty || !title.trim()}
              onPress={() => {
                save.mutate();
              }}
            >
              {t("paperEditor.save")}
            </Button>
            <label className="flex flex-col gap-1 text-sm font-medium text-slate-700">
              {t("paperEditor.setCount")}
              <select
                className={inputClass}
                value={setCount}
                onChange={(e) => {
                  setSetCount(Number(e.target.value));
                }}
              >
                {[1, 2, 3, 4].map((n) => (
                  <option key={n} value={n}>
                    {n}
                  </option>
                ))}
              </select>
            </label>
            <Button
              isDisabled={dirty || used.size === 0 || unapproved}
              isPending={publish.isPending}
              onPress={() => {
                publish.mutate();
              }}
            >
              {t("paperEditor.publish")}
            </Button>
          </div>
          {dirty && <p className="text-sm text-slate-600">{t("paperEditor.saveBeforePublish")}</p>}
          {unapproved && <p className="text-sm text-slate-600">{t("paperEditor.approveFirst")}</p>}
        </>
      )}
      <Link to="/papers" className="text-blue-900 underline">
        {t("paperEditor.back")}
      </Link>

      {picking && (
        <QuestionPicker
          exclude={used}
          onClose={() => {
            setPicking(null);
          }}
          onAdd={(questions) => {
            const target = sections.find((s) => s.key === picking);
            if (target) change(target.key, { questions: [...target.questions, ...questions] });
            setPicking(null);
          }}
        />
      )}
    </div>
  );
}

export function PaperEditorPage() {
  const { paperId = "" } = useParams();
  const paper = useQuery({
    queryKey: ["paper", paperId],
    queryFn: () => apiFetch<Paper>(`${CONTENT_API}/papers/${paperId}`),
    staleTime: Infinity,
  });
  if (paper.isPending) return <Loading />;
  if (paper.isError) return <ErrorNotice error={paper.error} />;
  return (
    <Builder
      key={`${paper.data.id}:${paper.data.updated_at}:${paper.data.status}`}
      paper={paper.data}
    />
  );
}
