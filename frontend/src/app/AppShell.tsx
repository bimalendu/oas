import { ToggleButton, ToggleButtonGroup } from "react-aria-components";
import { useTranslation } from "react-i18next";
import { Outlet } from "react-router";

import { LANGUAGES } from "./i18n";

export function AppShell() {
  const { t, i18n } = useTranslation();

  return (
    <div className="min-h-dvh bg-slate-50 text-slate-900">
      <header className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 bg-white px-4 py-3">
        <span className="text-lg font-semibold">{t("appName")}</span>
        <ToggleButtonGroup
          aria-label={t("language")}
          selectionMode="single"
          disallowEmptySelection
          selectedKeys={[i18n.language]}
          onSelectionChange={(keys) => {
            const [lang] = [...keys];
            if (typeof lang === "string") void i18n.changeLanguage(lang);
          }}
          className="flex overflow-hidden rounded-md border border-slate-300"
        >
          {LANGUAGES.map(({ code, label }) => (
            <ToggleButton
              key={code}
              id={code}
              lang={code}
              className="px-3 py-1 text-sm outline-none data-[focus-visible]:ring-2 data-[focus-visible]:ring-blue-600 data-[selected]:bg-blue-900 data-[selected]:text-white"
            >
              {label}
            </ToggleButton>
          ))}
        </ToggleButtonGroup>
      </header>
      <main className="mx-auto w-full max-w-xl p-4">
        <Outlet />
      </main>
    </div>
  );
}
