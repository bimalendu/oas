import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Form } from "react-aria-components";
import { useTranslation } from "react-i18next";
import { Link, useNavigate } from "react-router";

import { apiFetch, CONTENT_API } from "../shared/api";
import type { Paper, PaperSummary } from "../shared/types";
import {
  Badge,
  Button,
  Card,
  ErrorNotice,
  Field,
  formatDateTime,
  Loading,
  PageHeader,
} from "../shared/ui";

export function PapersPage() {
  const { t, i18n } = useTranslation();
  const navigate = useNavigate();
  const papers = useQuery({
    queryKey: ["papers"],
    queryFn: () => apiFetch<PaperSummary[]>(`${CONTENT_API}/papers`),
  });
  const [title, setTitle] = useState("");
  const create = useMutation({
    mutationFn: () =>
      apiFetch<Paper>(`${CONTENT_API}/papers`, { method: "POST", body: { title: title.trim() } }),
    onSuccess: (paper) => {
      void navigate(`/papers/${paper.id}`);
    },
  });

  return (
    <>
      <PageHeader title={t("papers.title")} />
      <Card className="mb-4">
        <Form
          className="flex flex-wrap items-end gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            if (title.trim()) create.mutate();
          }}
        >
          <Field
            label={t("papers.newTitle")}
            value={title}
            onChange={setTitle}
            isRequired
            className="min-w-64 flex-1"
          />
          <Button type="submit" variant="primary" isPending={create.isPending}>
            {t("papers.create")}
          </Button>
        </Form>
        {create.isError && <ErrorNotice error={create.error} />}
      </Card>
      {papers.isPending && <Loading />}
      {papers.isError && <ErrorNotice error={papers.error} />}
      {papers.data && (
        <ul className="flex flex-col divide-y divide-slate-200 rounded-lg border border-slate-200 bg-white">
          {papers.data.length === 0 && <li className="p-3 text-slate-600">{t("papers.none")}</li>}
          {papers.data.map((p) => (
            <li key={p.id} className="flex flex-wrap items-center gap-3 p-3">
              <Link to={`/papers/${p.id}`} className="flex-1 text-blue-900 underline">
                {p.title}
              </Link>
              <span className="text-sm text-slate-600">
                {t("papers.summary", { count: p.question_count, marks: p.total_marks })}
              </span>
              <Badge tone={p.status === "published" ? "green" : "slate"}>
                {t(`papers.status.${p.status}`)}
              </Badge>
              <span className="text-xs text-slate-500">
                {formatDateTime(p.updated_at, i18n.language)}
              </span>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}
