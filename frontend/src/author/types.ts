export type { Question, QuestionInput, QuestionStatus, QuestionSummary } from "../shared/types";
import type { QuestionSummary } from "../shared/types";

export interface QuestionList {
  items: QuestionSummary[];
  limit: number;
  offset: number;
}
