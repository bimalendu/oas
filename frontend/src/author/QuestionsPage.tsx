import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import { apiFetch, CONTENT_API, query } from "../shared/api";
import type { QuestionList, QuestionStatus } from "./types";
import {
  Badge,
  Button,
  ErrorNotice,
  Field,
  formatDateTime,
  inputClass,
  Loading,
  PageHeader,
} from "../shared/ui";

const PAGE = 50;
export const STATUS_TONE = { draft: "slate", in_review: "amber", approved: "green" } as const;

export function QuestionsPage() {
  const { t, i18n } = useTranslation();
  const [status, setStatus] = useState<QuestionStatus | "">("");
  const [tag, setTag] = useState("");
  const [offset, setOffset] = useState(0);
  const list = useQuery({
    queryKey: ["questions", status, tag, offset],
    queryFn: () =>
      apiFetch<QuestionList>(
        `${CONTENT_API}/questions${query({ status, tag: tag.trim().toLowerCase(), limit: PAGE, offset })}`,
      ),
    placeholderData: keepPreviousData,
  });

  return (
    <>
      <PageHeader
        title={t("questions.title")}
        actions={
          <Link
            to="/questions/new"
            className="rounded-md bg-blue-900 px-4 py-2 font-medium text-white"
          >
            {t("questions.new")}
          </Link>
        }
      />
      <div className="mb-4 flex flex-wrap items-end gap-3">
        <label className="flex flex-col gap-1 text-sm font-medium text-slate-700">
          {t("questions.status")}
          <select
            className={inputClass}
            value={status}
            onChange={(e) => {
              setStatus(e.target.value as QuestionStatus | "");
              setOffset(0);
            }}
          >
            <option value="">{t("questions.anyStatus")}</option>
            <option value="draft">{t("questions.statuses.draft")}</option>
            <option value="in_review">{t("questions.statuses.in_review")}</option>
            <option value="approved">{t("questions.statuses.approved")}</option>
          </select>
        </label>
        <Field
          label={t("questions.tag")}
          value={tag}
          onChange={(v) => {
            setTag(v);
            setOffset(0);
          }}
          className="w-48"
        />
      </div>
      {list.isPending && <Loading />}
      {list.isError && <ErrorNotice error={list.error} />}
      {list.data && (
        <>
          {list.data.items.length === 0 && <p className="text-slate-600">{t("questions.none")}</p>}
          <ul className="flex flex-col divide-y divide-slate-200 rounded-lg border border-slate-200 bg-white">
            {list.data.items.map((q) => (
              <li key={q.id} className="flex flex-wrap items-center gap-3 p-3">
                <Link
                  to={`/questions/${q.id}`}
                  className="min-w-0 flex-1 truncate text-blue-900 underline"
                  lang={q.locale}
                >
                  {q.preview || t("questions.untitled")}
                </Link>
                <span className="text-xs text-slate-600">{t(`questions.types.${q.type}`)}</span>
                <span className="text-xs text-slate-600">
                  {q.locale === "or" ? "ଓଡ଼ିଆ" : "English"}
                </span>
                {q.tags.map((tg) => (
                  <Badge key={tg}>{tg}</Badge>
                ))}
                <Badge tone={STATUS_TONE[q.status]}>{t(`questions.statuses.${q.status}`)}</Badge>
                <span className="text-xs text-slate-500">
                  {formatDateTime(q.updated_at, i18n.language)}
                </span>
              </li>
            ))}
          </ul>
          <div className="mt-3 flex gap-2">
            <Button
              size="sm"
              isDisabled={offset === 0}
              onPress={() => {
                setOffset(Math.max(0, offset - PAGE));
              }}
            >
              {t("previous")}
            </Button>
            <Button
              size="sm"
              isDisabled={list.data.items.length < PAGE}
              onPress={() => {
                setOffset(offset + PAGE);
              }}
            >
              {t("next")}
            </Button>
          </div>
        </>
      )}
    </>
  );
}
