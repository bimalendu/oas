import { useMutation } from "@tanstack/react-query";
import { Button, Form, Input, Label, TextField } from "react-aria-components";
import { useTranslation } from "react-i18next";
import { useNavigate } from "react-router";

import { ApiError, login } from "../shared/api";

const fieldClass = "flex flex-col gap-1";
const inputClass =
  "rounded-md border border-slate-300 bg-white px-3 py-2 outline-none data-[focused]:border-blue-700 data-[focused]:ring-2 data-[focused]:ring-blue-200";

function field(data: FormData, name: string): string {
  const value = data.get(name);
  return typeof value === "string" ? value : "";
}

export function LoginPage() {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const mutation = useMutation({
    mutationFn: (v: { tenant: string; email: string; password: string }) =>
      login(v.tenant, v.email, v.password),
    onSuccess: () => {
      void navigate("/", { replace: true });
    },
  });

  const error = mutation.error;
  const errorKey =
    error instanceof ApiError && error.status === 401
      ? "login.invalid"
      : error instanceof ApiError && error.status === 429
        ? "login.tooMany"
        : "genericError";

  return (
    <section className="mt-8 rounded-lg border border-slate-200 bg-white p-6 shadow-sm">
      <h1 className="mb-4 text-2xl font-semibold">{t("login.title")}</h1>
      <Form
        className="flex flex-col gap-4"
        onSubmit={(e) => {
          e.preventDefault();
          const data = new FormData(e.currentTarget);
          mutation.mutate({
            tenant: field(data, "tenant"),
            email: field(data, "email"),
            password: field(data, "password"),
          });
        }}
      >
        <TextField name="tenant" isRequired autoComplete="organization" className={fieldClass}>
          <Label>{t("login.organisation")}</Label>
          <Input className={inputClass} autoCapitalize="none" spellCheck={false} />
        </TextField>
        <TextField
          name="email"
          type="email"
          isRequired
          autoComplete="username"
          className={fieldClass}
        >
          <Label>{t("login.email")}</Label>
          <Input className={inputClass} />
        </TextField>
        <TextField
          name="password"
          type="password"
          isRequired
          autoComplete="current-password"
          className={fieldClass}
        >
          <Label>{t("login.password")}</Label>
          <Input className={inputClass} />
        </TextField>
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
