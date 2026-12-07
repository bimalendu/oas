import { ToggleButton, ToggleButtonGroup } from "react-aria-components";
import { useTranslation } from "react-i18next";

import { LANGUAGES } from "./i18n";

export function LanguageToggle() {
  const { t, i18n } = useTranslation();
  return (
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
  );
}
