import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Button } from "react-aria-components";
import { useTranslation } from "react-i18next";
import { useNavigate } from "react-router";

import { apiFetch, logout, type Me } from "../shared/api";

export function HomePage() {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const me = useQuery({ queryKey: ["me"], queryFn: () => apiFetch<Me>("/me") });

  if (me.isPending) return <p role="status">{t("loading")}</p>;
  if (me.isError) return <p role="alert">{t("genericError")}</p>;

  return (
    <section className="mt-8 flex flex-col gap-4 rounded-lg border border-slate-200 bg-white p-6 shadow-sm">
      <h1 className="text-2xl font-semibold">{t("home.welcome", { name: me.data.full_name })}</h1>
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-2">
        <dt className="text-slate-600">{t("home.organisation")}</dt>
        <dd>{me.data.tenant.name}</dd>
        <dt className="text-slate-600">{t("home.roles")}</dt>
        <dd>{me.data.roles.map((r) => t(`roles.${r}`)).join(", ")}</dd>
      </dl>
      <Button
        className="self-start rounded-md border border-slate-300 px-4 py-2 outline-none data-[focus-visible]:ring-2 data-[focus-visible]:ring-blue-600"
        onPress={() => {
          void logout().then(() => {
            queryClient.clear();
            return navigate("/login", { replace: true });
          });
        }}
      >
        {t("home.signOut")}
      </Button>
    </section>
  );
}
