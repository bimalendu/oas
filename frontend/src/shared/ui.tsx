import type { ReactNode } from "react";
import {
  Button as AriaButton,
  type ButtonProps,
  CheckboxButton,
  CheckboxField,
  type CheckboxFieldProps,
  Dialog,
  FieldError,
  Heading,
  Input,
  Label,
  Modal as AriaModal,
  ModalOverlay,
  TextArea,
  TextField,
  type TextFieldProps,
} from "react-aria-components";
import { useTranslation } from "react-i18next";

import { ApiError } from "./api";

const focusRing = "outline-none data-[focus-visible]:ring-2 data-[focus-visible]:ring-blue-500";

const VARIANTS = {
  primary:
    "bg-blue-900 text-white data-[hovered]:bg-blue-800 data-[disabled]:bg-slate-400 data-[pending]:opacity-70",
  secondary:
    "border border-slate-300 bg-white text-slate-900 data-[hovered]:bg-slate-50 data-[disabled]:text-slate-400",
  danger: "bg-red-700 text-white data-[hovered]:bg-red-600 data-[disabled]:bg-slate-400",
  ghost: "text-blue-900 data-[hovered]:bg-blue-50 data-[disabled]:text-slate-400",
} as const;

export function Button({
  variant = "secondary",
  size = "md",
  className = "",
  ...props
}: ButtonProps & {
  variant?: keyof typeof VARIANTS;
  size?: "sm" | "md";
  className?: string;
}) {
  const padding = size === "sm" ? "px-2.5 py-1 text-sm" : "px-4 py-2";
  return (
    <AriaButton
      {...props}
      className={`inline-flex items-center justify-center gap-1 rounded-md font-medium ${padding} ${VARIANTS[variant]} ${focusRing} ${className}`}
    />
  );
}

export const inputClass =
  "w-full rounded-md border border-slate-300 bg-white px-3 py-2 outline-none data-[focused]:border-blue-700 data-[focused]:ring-2 data-[focused]:ring-blue-200 data-[invalid]:border-red-600";

export function Field({
  label,
  description,
  multiline = false,
  className = "",
  inputClassName = "",
  inputProps,
  ...props
}: Omit<TextFieldProps, "className"> & {
  label: ReactNode;
  description?: ReactNode;
  multiline?: boolean;
  className?: string;
  inputClassName?: string;
  inputProps?: {
    spellCheck?: boolean;
    dir?: string;
    autoCapitalize?: string;
    placeholder?: string;
    rows?: number;
  };
}) {
  return (
    <TextField {...props} className={`flex flex-col gap-1 ${className}`}>
      <Label className="text-sm font-medium text-slate-700">{label}</Label>
      {multiline ? (
        <TextArea className={`${inputClass} min-h-24 ${inputClassName}`} {...inputProps} />
      ) : (
        <Input className={`${inputClass} ${inputClassName}`} {...inputProps} />
      )}
      {description && <p className="text-xs text-slate-600">{description}</p>}
      <FieldError className="text-sm text-red-700" />
    </TextField>
  );
}

export function Checkbox({
  children,
  ...props
}: Omit<CheckboxFieldProps, "children"> & { children: ReactNode }) {
  return (
    <CheckboxField {...props}>
      <CheckboxButton className={`group flex cursor-pointer items-center gap-2 ${focusRing}`}>
        <span
          aria-hidden
          className="flex size-5 items-center justify-center rounded border border-slate-400 bg-white group-data-[selected]:border-blue-900 group-data-[selected]:bg-blue-900 group-data-[focus-visible]:ring-2 group-data-[focus-visible]:ring-blue-500"
        >
          <svg
            viewBox="0 0 16 16"
            className="hidden size-3.5 fill-none stroke-white stroke-[3] group-data-[selected]:block"
          >
            <path d="M3 8.5l3 3 7-7" />
          </svg>
        </span>
        {children}
      </CheckboxButton>
    </CheckboxField>
  );
}

export function Modal({
  isOpen,
  onOpenChange,
  title,
  children,
  wide = false,
}: {
  isOpen: boolean;
  onOpenChange: (open: boolean) => void;
  title: ReactNode;
  children: ReactNode;
  wide?: boolean;
}) {
  return (
    <ModalOverlay
      isOpen={isOpen}
      onOpenChange={onOpenChange}
      isDismissable
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4"
    >
      <AriaModal
        className={`max-h-full w-full overflow-auto rounded-lg bg-white p-6 shadow-xl ${wide ? "max-w-3xl" : "max-w-lg"}`}
      >
        <Dialog className="flex flex-col gap-4 outline-none">
          <Heading slot="title" className="text-lg font-semibold">
            {title}
          </Heading>
          {children}
        </Dialog>
      </AriaModal>
    </ModalOverlay>
  );
}

export function PageHeader({ title, actions }: { title: ReactNode; actions?: ReactNode }) {
  return (
    <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
      <h1 className="text-2xl font-semibold">{title}</h1>
      {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
    </div>
  );
}

export function Card({ children, className = "" }: { children: ReactNode; className?: string }) {
  return (
    <section className={`rounded-lg border border-slate-200 bg-white p-4 shadow-sm ${className}`}>
      {children}
    </section>
  );
}

export function Loading() {
  const { t } = useTranslation();
  return (
    <p role="status" className="p-4 text-slate-600">
      {t("loading")}
    </p>
  );
}

/** An error from the API, with the server's explanation when it gave one. */
export function ErrorNotice({ error }: { error: unknown }) {
  const { t } = useTranslation();
  const message =
    error instanceof ApiError && error.detail
      ? error.detail
      : error instanceof ApiError && error.status === 403
        ? t("errors.forbidden")
        : error instanceof TypeError
          ? t("errors.offline")
          : t("genericError");
  return (
    <p role="alert" className="rounded-md bg-red-50 p-3 text-sm text-red-800">
      {message}
    </p>
  );
}

export function Notice({
  tone = "info",
  children,
}: {
  tone?: "info" | "success" | "warning";
  children: ReactNode;
}) {
  const tones = {
    info: "bg-blue-50 text-blue-900",
    success: "bg-green-50 text-green-900",
    warning: "bg-amber-50 text-amber-900",
  };
  return (
    <p role="status" className={`rounded-md p-3 text-sm ${tones[tone]}`}>
      {children}
    </p>
  );
}

export function Badge({
  children,
  tone = "slate",
}: {
  children: ReactNode;
  tone?: "slate" | "green" | "amber" | "blue" | "red";
}) {
  const tones = {
    slate: "bg-slate-100 text-slate-800",
    green: "bg-green-100 text-green-900",
    amber: "bg-amber-100 text-amber-900",
    blue: "bg-blue-100 text-blue-900",
    red: "bg-red-100 text-red-900",
  };
  return (
    <span className={`inline-block rounded px-2 py-0.5 text-xs font-medium ${tones[tone]}`}>
      {children}
    </span>
  );
}

export function formatDateTime(iso: string | null | undefined, lang: string): string {
  if (!iso) return "—";
  return new Intl.DateTimeFormat(lang === "or" ? "or-IN" : "en-IN", {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(new Date(iso));
}
