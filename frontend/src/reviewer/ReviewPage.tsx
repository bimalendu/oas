import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import type { QuestionList } from "../author/types";
import { apiFetch, CONTENT_API, query } from "../shared/api";
import { QuestionPreview } from "../shared/QuestionPreview";
import type { Question } from "../shared/types";
import { Button, Card, ErrorNotice, Field, Loading, Notice, PageHeader } from "../shared/ui";

function ReviewPanel({ questionId, onDone }: { questionId: string; onDone: () => void }) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [note, setNote] = useState("");
  const question = useQuery({
    queryKey: ["question", questionId],
    queryFn: () => apiFetch<Question>(`${CONTENT_API}/questions/${questionId}`),
  });
  const decide = useMutation({
    mutationFn: (decision: "approve" | "return") =>
      apiFetch<Question>(`${CONTENT_API}/questions/${questionId}/review`, {
        method: "POST",
        body: { decision, note: note.trim() || null },
      }),
    onSuccess: (saved) => {
      queryClient.setQueryData(["question", saved.id], saved);
      void queryClient.invalidateQueries({ queryKey: ["questions"] });
      onDone();
    },
  });

  if (question.isPending) return <Loading />;
  if (question.isError) return <ErrorNotice error={question.error} />;
  return (
    <Card className="flex flex-col gap-4">
      <p className="text-sm text-slate-600">
        {t(`questions.types.${question.data.type}`)} · {question.data.tags.join(", ")}
      </p>
      <QuestionPreview question={question.data} />
      <Field
        label={t("review.note")}
        description={t("review.noteHelp")}
        multiline
        value={note}
        onChange={setNote}
      />
      {decide.isError && <ErrorNotice error={decide.error} />}
      <div className="flex flex-wrap gap-2">
        <Button
          variant="primary"
          isPending={decide.isPending && decide.variables === "approve"}
          onPress={() => {
            decide.mutate("approve");
          }}
        >
          {t("review.approve")}
        </Button>
        <Button
          isDisabled={!note.trim()}
          isPending={decide.isPending && decide.variables === "return"}
          onPress={() => {
            decide.mutate("return");
          }}
        >
          {t("review.return")}
        </Button>
      </div>
    </Card>
  );
}

export function ReviewPage() {
  const { t } = useTranslation();
  const [current, setCurrent] = useState<string | null>(null);
  const [done, setDone] = useState(0);
  const queue = useQuery({
    queryKey: ["questions", "in_review"],
    queryFn: () =>
      apiFetch<QuestionList>(
        `${CONTENT_API}/questions${query({ status: "in_review", limit: 200 })}`,
      ),
  });

  return (
    <>
      <PageHeader title={t("review.title")} />
      {done > 0 && <Notice tone="success">{t("review.doneCount", { count: done })}</Notice>}
      {queue.isPending && <Loading />}
      {queue.isError && <ErrorNotice error={queue.error} />}
      {queue.data && (
        <div className="mt-3 grid gap-4 md:grid-cols-[18rem_1fr]">
          <ul className="flex flex-col divide-y divide-slate-200 rounded-lg border border-slate-200 bg-white">
            {queue.data.items.length === 0 && (
              <li className="p-3 text-slate-600">{t("review.empty")}</li>
            )}
            {queue.data.items.map((q) => (
              <li key={q.id}>
                <Button
                  variant="ghost"
                  className={`w-full justify-start! text-start ${current === q.id ? "bg-blue-50" : ""}`}
                  onPress={() => {
                    setCurrent(q.id);
                  }}
                >
                  <span lang={q.locale} className="truncate">
                    {q.preview || t("questions.untitled")}
                  </span>
                </Button>
              </li>
            ))}
          </ul>
          {current ? (
            <ReviewPanel
              key={current}
              questionId={current}
              onDone={() => {
                setCurrent(null);
                setDone((n) => n + 1);
              }}
            />
          ) : (
            queue.data.items.length > 0 && <p className="text-slate-600">{t("review.pick")}</p>
          )}
        </div>
      )}
    </>
  );
}
