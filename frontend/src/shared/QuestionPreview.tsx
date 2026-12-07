import { useTranslation } from "react-i18next";

import { RichText } from "./richtext/RichText";
import { useMediaUrls } from "./richtext/media";
import { mediaIds } from "./richtext/walk";
import type { Question } from "./types";

/** A question as staff see it, with the answer key marked. */
export function QuestionPreview({ question }: { question: Question }) {
  const { t } = useTranslation();
  const resolve = useMediaUrls(mediaIds(question.body, ...question.options.map((o) => o.body)));
  return (
    <div lang={question.locale} className="flex flex-col gap-3">
      <RichText doc={question.body} resolveImage={resolve} className="leading-relaxed" />
      <ol className="flex flex-col gap-2">
        {question.options.map((o) => {
          const correct = question.correct_keys.includes(o.key);
          return (
            <li
              key={o.key}
              className={`flex gap-3 rounded-md border p-2 ${correct ? "border-green-600 bg-green-50" : "border-slate-200"}`}
            >
              <span className="font-semibold">{o.key}</span>
              <RichText doc={o.body} resolveImage={resolve} className="flex-1" />
              {correct && (
                <span className="text-sm font-medium text-green-800">{t("review.correct")}</span>
              )}
            </li>
          );
        })}
      </ol>
    </div>
  );
}
