import { useQueryClient } from "@tanstack/react-query";
import { Suspense } from "react";
import { Button } from "react-aria-components";
import { useTranslation } from "react-i18next";
import { NavLink, Outlet, useNavigate } from "react-router";

import { rememberUser } from "../candidate/device";
import { logout } from "../shared/api";
import { hasRole, useMe } from "../shared/me";
import type { RoleCode } from "../shared/types";
import { Loading } from "../shared/ui";
import { LanguageToggle } from "./LanguageToggle";

const NAV: { to: string; label: string; roles: RoleCode[] }[] = [
  { to: "/questions", label: "nav.questions", roles: ["author", "reviewer", "admin"] },
  { to: "/review", label: "nav.review", roles: ["reviewer", "admin"] },
  { to: "/papers", label: "nav.papers", roles: ["author", "admin"] },
  { to: "/admin/exams", label: "nav.exams", roles: ["admin"] },
  { to: "/admin/users", label: "nav.users", roles: ["admin"] },
];

const linkClass = ({ isActive }: { isActive: boolean }) =>
  `rounded px-2 py-1 text-sm ${isActive ? "bg-blue-100 text-blue-900" : "text-slate-700 hover:bg-slate-100"}`;

export function AppShell() {
  const { t } = useTranslation();
  const me = useMe();
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  return (
    <div className="min-h-dvh bg-slate-50 text-slate-900">
      <header className="flex flex-wrap items-center gap-3 border-b border-slate-200 bg-white px-4 py-3 print:hidden">
        <NavLink to="/" className="text-lg font-semibold">
          {t("appName")}
        </NavLink>
        {me.data && (
          <nav aria-label={t("nav.label")} className="flex flex-wrap gap-1">
            <NavLink to="/" end className={linkClass}>
              {t("nav.home")}
            </NavLink>
            {NAV.filter((item) => hasRole(me.data, ...item.roles)).map((item) => (
              <NavLink key={item.to} to={item.to} className={linkClass}>
                {t(item.label)}
              </NavLink>
            ))}
          </nav>
        )}
        <div className="ms-auto flex items-center gap-3">
          <LanguageToggle />
          {me.data && (
            <Button
              className="rounded-md border border-slate-300 px-3 py-1 text-sm outline-none data-[focus-visible]:ring-2 data-[focus-visible]:ring-blue-600"
              onPress={() => {
                void logout().then(() => {
                  rememberUser(null);
                  queryClient.clear();
                  return navigate("/login", { replace: true });
                });
              }}
            >
              {t("home.signOut")}
            </Button>
          )}
        </div>
      </header>
      <main className="mx-auto w-full max-w-5xl p-4">
        <Suspense fallback={<Loading />}>
          <Outlet />
        </Suspense>
      </main>
    </div>
  );
}
