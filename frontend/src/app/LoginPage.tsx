import { useMutation } from "@tanstack/react-query";
import { Button, Form } from "react-aria-components";
import { useTranslation } from "react-i18next";
import { useLocation, useNavigate } from "react-router";

import { ApiError, login } from "../shared/api";
import { formText } from "../shared/hooks";
import { fetchMe } from "../shared/me";
import { Field } from "../shared/ui";

/** Only same-app paths, so a crafted link can't send people elsewhere after signing in. */
function safeFrom(state: unknown): string {
  const from = (state as { from?: unknown } | null)?.from;
  return typeof from === "string" && from.startsWith("/") && !from.startsWith("//") ? from : "/";
}

export function LoginPage() {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const location = useLocation();
  const mutation = useMutation({
    mutationFn: async (v: { tenant: string; login: string; password: string }) => {
      await login(v.tenant, v.login, v.password);
      await fetchMe(); // remembers who is signed in, for resuming an exam offline
    },
    onSuccess: () => {
      void navigate(safeFrom(location.state), { replace: true });
    },
  });

  const error = mutation.error;
  const errorKey =
    error instanceof ApiError && error.status === 401
      ? "login.invalid"
      : error instanceof ApiError && error.status === 429
        ? "login.tooMany"
        : error instanceof TypeError
          ? "errors.offline"
          : "genericError";

  return (
    <section className="mx-auto mt-8 max-w-md rounded-lg border border-slate-200 bg-white p-6 shadow-sm">
      <h1 className="mb-4 text-2xl font-semibold">{t("login.title")}</h1>
      <Form
        className="flex flex-col gap-4"
        onSubmit={(e) => {
          e.preventDefault();
          const data = new FormData(e.currentTarget);
          mutation.mutate({
            tenant: formText(data, "tenant"),
            login: formText(data, "login"),
            password: formText(data, "password"),
          });
        }}
      >
        <Field
          name="tenant"
          label={t("login.organisation")}
          isRequired
          autoComplete="organization"
          inputProps={{ autoCapitalize: "none", spellCheck: false }}
        />
        <Field
          name="login"
          label={t("login.login")}
          description={t("login.loginHelp")}
          isRequired
          autoComplete="username"
          inputProps={{ autoCapitalize: "none", spellCheck: false }}
        />
        <Field
          name="password"
          type="password"
          label={t("login.password")}
          isRequired
          autoComplete="current-password"
        />
        {mutation.isError && (
          <p role="alert" className="rounded-md bg-red-50 p-3 text-sm text-red-800">
            {t(errorKey)}
          </p>
        )}
        <Button
          type="submit"
          isPending={mutation.isPending}
          className="rounded-md bg-blue-900 px-4 py-2 font-medium text-white outline-none data-[focus-visible]:ring-2 data-[focus-visible]:ring-blue-400 data-[pending]:opacity-70"
        >
          {mutation.isPending ? t("login.submitting") : t("login.submit")}
        </Button>
      </Form>
    </section>
  );
}
