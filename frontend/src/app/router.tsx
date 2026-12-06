import { createBrowserRouter } from "react-router";

import { AppShell } from "./AppShell";
import { HomePage } from "./HomePage";
import { LoginPage } from "./LoginPage";
import { RequireAuth } from "./RequireAuth";

export const router = createBrowserRouter([
  {
    element: <AppShell />,
    children: [
      { path: "/login", element: <LoginPage /> },
      {
        element: <RequireAuth />,
        children: [{ index: true, element: <HomePage /> }],
      },
    ],
  },
]);
