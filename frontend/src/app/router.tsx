import { lazy } from "react";
import { createBrowserRouter } from "react-router";

import { ExamPage } from "../candidate/ExamPage";
import { ResultPage } from "../candidate/ResultPage";
import { AppShell } from "./AppShell";
import { ExamShell } from "./ExamShell";
import { HomePage } from "./HomePage";
import { LoginPage } from "./LoginPage";
import { RequireAuth, RequireRole } from "./RequireAuth";

// Staff pages load on demand, so candidates on slow connections download less.
const QuestionsPage = lazy(() =>
  import("../author/QuestionsPage").then((m) => ({ default: m.QuestionsPage })),
);
const QuestionEditorPage = lazy(() =>
  import("../author/QuestionEditorPage").then((m) => ({ default: m.QuestionEditorPage })),
);
const PapersPage = lazy(() =>
  import("../author/PapersPage").then((m) => ({ default: m.PapersPage })),
);
const PaperEditorPage = lazy(() =>
  import("../author/PaperEditorPage").then((m) => ({ default: m.PaperEditorPage })),
);
const ReviewPage = lazy(() =>
  import("../reviewer/ReviewPage").then((m) => ({ default: m.ReviewPage })),
);
const UsersPage = lazy(() => import("../admin/UsersPage").then((m) => ({ default: m.UsersPage })));
const ExamsPage = lazy(() => import("../admin/ExamsPage").then((m) => ({ default: m.ExamsPage })));
const ExamDetailPage = lazy(() =>
  import("../admin/ExamDetailPage").then((m) => ({ default: m.ExamDetailPage })),
);

export const router = createBrowserRouter([
  {
    // The exam runs full-screen, and must open offline from local data.
    element: <ExamShell />,
    children: [
      {
        element: <RequireAuth allowOffline />,
        children: [{ path: "/exam/:examId", element: <ExamPage /> }],
      },
    ],
  },
  {
    element: <AppShell />,
    children: [
      { path: "/login", element: <LoginPage /> },
      {
        element: <RequireAuth />,
        children: [
          { index: true, element: <HomePage /> },
          { path: "/results/:examId", element: <ResultPage /> },
          {
            element: <RequireRole roles={["author", "reviewer", "admin"]} />,
            children: [
              { path: "/questions", element: <QuestionsPage /> },
              { path: "/questions/new", element: <QuestionEditorPage /> },
              { path: "/questions/:questionId", element: <QuestionEditorPage /> },
            ],
          },
          {
            element: <RequireRole roles={["reviewer", "admin"]} />,
            children: [{ path: "/review", element: <ReviewPage /> }],
          },
          {
            element: <RequireRole roles={["author", "admin"]} />,
            children: [
              { path: "/papers", element: <PapersPage /> },
              { path: "/papers/:paperId", element: <PaperEditorPage /> },
            ],
          },
          {
            element: <RequireRole roles={["admin"]} />,
            children: [
              { path: "/admin/users", element: <UsersPage /> },
              { path: "/admin/exams", element: <ExamsPage /> },
              { path: "/admin/exams/:examId", element: <ExamDetailPage /> },
            ],
          },
        ],
      },
    ],
  },
]);
