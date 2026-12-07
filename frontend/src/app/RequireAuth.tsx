import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { Navigate, Outlet, useLocation } from "react-router";

import { isNetworkError, refreshSession } from "../shared/api";
import { useAuthStore } from "../shared/authStore";
import { hasRole, useMe } from "../shared/me";
import type { RoleCode } from "../shared/types";
import { ErrorNotice, Loading } from "../shared/ui";

/**
 * Renders the child routes once there is an access token, restoring the session from the
 * refresh cookie after a reload; otherwise sends the user to /login. With `allowOffline`
 * (the exam), a failed restore because the device is offline still renders the page: an
 * exam already started here carries on from local storage and syncs once back online.
 */
export function RequireAuth({ allowOffline = false }: { allowOffline?: boolean }) {
  const { t } = useTranslation();
  const location = useLocation();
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
  if (allowOffline && restore.isError && isNetworkError(restore.error)) return <Outlet />;
  return <Navigate to="/login" replace state={{ from: location.pathname }} />;
}

/** Hides a page from users without the role (the API enforces it regardless). */
export function RequireRole({ roles }: { roles: RoleCode[] }) {
  const me = useMe();
  if (me.isPending) return <Loading />;
  if (me.isError) return <ErrorNotice error={me.error} />;
  if (!hasRole(me.data, ...roles)) return <Navigate to="/" replace />;
  return <Outlet />;
}
