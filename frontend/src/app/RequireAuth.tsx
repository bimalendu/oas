import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { Navigate, Outlet } from "react-router";

import { refreshSession } from "../shared/api";
import { useAuthStore } from "../shared/authStore";

/** Renders the child routes once there is an access token, restoring the session from the
 * refresh cookie after a reload; otherwise sends the user to /login. */
export function RequireAuth() {
  const { t } = useTranslation();
  const token = useAuthStore((s) => s.accessToken);
  const restore = useQuery({
    queryKey: ["session-restore"],
    queryFn: refreshSession,
    enabled: token === null,
    retry: false,
    staleTime: Infinity,
    gcTime: 0,
  });

  if (token) return <Outlet />;
  if (restore.isPending) return <p role="status">{t("loading")}</p>;
  return <Navigate to="/login" replace />;
}
