import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import { MyExamsPage } from "../candidate/MyExamsPage";
import { hasRole, useMe } from "../shared/me";
import { Card, ErrorNotice, Loading } from "../shared/ui";

const TILES = [
  { to: "/questions", key: "questions", roles: ["author", "reviewer", "admin"] },
  { to: "/review", key: "review", roles: ["reviewer", "admin"] },
  { to: "/papers", key: "papers", roles: ["author", "admin"] },
  { to: "/admin/exams", key: "exams", roles: ["admin"] },
  { to: "/admin/users", key: "users", roles: ["admin"] },
] as const;

export function HomePage() {
  const { t } = useTranslation();
  const me = useMe();

  if (me.isPending) return <Loading />;
  if (me.isError) return <ErrorNotice error={me.error} />;

  const staff = hasRole(me.data, "admin", "author", "reviewer");
  return (
    <div className="flex flex-col gap-6">
      <section>
        <h1 className="text-2xl font-semibold">{t("home.welcome", { name: me.data.full_name })}</h1>
        <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
          <dt className="text-slate-600">{t("home.organisation")}</dt>
          <dd>{me.data.tenant.name}</dd>
          <dt className="text-slate-600">{t("home.roles")}</dt>
          <dd>{me.data.roles.map((r) => t(`roles.${r}`)).join(", ")}</dd>
        </dl>
      </section>
      {staff && (
        <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {TILES.filter((tile) => hasRole(me.data, ...tile.roles)).map((tile) => (
            <li key={tile.to}>
              <Link to={tile.to} className="block h-full">
                <Card className="h-full hover:border-blue-300">
                  <p className="font-semibold text-blue-900">{t(`nav.${tile.key}`)}</p>
                  <p className="text-sm text-slate-600">{t(`home.tiles.${tile.key}`)}</p>
                </Card>
              </Link>
            </li>
          ))}
        </ul>
      )}
      {hasRole(me.data, "candidate") && <MyExamsPage />}
    </div>
  );
}
