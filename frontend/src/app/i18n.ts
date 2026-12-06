import i18n from "i18next";
import { initReactI18next } from "react-i18next";

import en from "../locales/en.json";
import or from "../locales/or.json";

export const LANGUAGES = [
  { code: "en", label: "English" },
  { code: "or", label: "ଓଡ଼ିଆ" },
] as const;
export type Language = (typeof LANGUAGES)[number]["code"];

const STORAGE_KEY = "oas.lang";

function initialLanguage(): Language {
  const stored = localStorage.getItem(STORAGE_KEY);
  return stored === "or" || stored === "en" ? stored : "en";
}

i18n.on("languageChanged", (lng) => {
  localStorage.setItem(STORAGE_KEY, lng);
  document.documentElement.lang = lng;
});

void i18n.use(initReactI18next).init({
  resources: { en: { translation: en }, or: { translation: or } },
  lng: initialLanguage(),
  fallbackLng: "en",
  interpolation: { escapeValue: false }, // React already escapes
});
document.documentElement.lang = i18n.language;

export default i18n;
