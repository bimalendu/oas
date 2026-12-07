import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { FileTrigger, Form } from "react-aria-components";
import { useTranslation } from "react-i18next";

import { apiFetch, IDENTITY_API } from "../shared/api";
import { formText } from "../shared/hooks";
import type { ImportedCandidate, RoleCode, User } from "../shared/types";
import {
  Badge,
  Button,
  Card,
  Checkbox,
  ErrorNotice,
  Field,
  inputClass,
  Loading,
  Modal,
  Notice,
  PageHeader,
} from "../shared/ui";
import { download, parseCandidates, toCsv } from "./csv";
import { useUsers } from "./users";

/** Shown once, then gone: the server keeps only password hashes. */
function CredentialSheet({
  created,
  onClose,
}: {
  created: ImportedCandidate[];
  onClose: () => void;
}) {
  const { t } = useTranslation();
  return (
    <Card className="print-sheet flex flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-2 print:hidden">
        <h2 className="text-lg font-semibold">
          {t("users.sheetTitle", { count: created.length })}
        </h2>
        <div className="flex gap-2">
          <Button
            variant="primary"
            onPress={() => {
              window.print();
            }}
          >
            {t("users.print")}
          </Button>
          <Button
            onPress={() => {
              download(
                "candidate-credentials.csv",
                toCsv([
                  ["roll_number", "full_name", "password"],
                  ...created.map((c) => [c.roll_number, c.full_name, c.password]),
                ]),
              );
            }}
          >
            {t("users.downloadCsv")}
          </Button>
          <Button variant="ghost" onPress={onClose}>
            {t("users.doneWithSheet")}
          </Button>
        </div>
      </div>
      <Notice tone="warning">{t("users.sheetWarning")}</Notice>
      <ul className="grid gap-3 sm:grid-cols-2 print:grid-cols-2">
        {created.map((c) => (
          <li
            key={c.id}
            className="break-inside-avoid rounded border border-dashed border-slate-400 p-3 text-sm"
          >
            <p className="font-semibold">{c.full_name}</p>
            <p>
              {t("users.rollNumber")}: <span className="font-mono">{c.roll_number}</span>
            </p>
            <p>
              {t("users.password")}:{" "}
              <span className="font-mono" data-testid="password">
                {c.password}
              </span>
            </p>
          </li>
        ))}
      </ul>
    </Card>
  );
}

function ImportCandidates({ onImported }: { onImported: (created: ImportedCandidate[]) => void }) {
  const { t } = useTranslation();
  const [text, setText] = useState("");
  const parsed = text.trim() ? parseCandidates(text) : null;
  const mutation = useMutation({
    mutationFn: () =>
      apiFetch<{ created: ImportedCandidate[] }>(`${IDENTITY_API}/users/import`, {
        method: "POST",
        body: { candidates: parsed?.rows ?? [] },
      }),
    onSuccess: (result) => {
      setText("");
      onImported(result.created);
    },
  });
  return (
    <Card className="flex flex-col gap-3">
      <h2 className="text-lg font-semibold">{t("users.importTitle")}</h2>
      <p className="text-sm text-slate-600">{t("users.importHelp")}</p>
      <FileTrigger
        acceptedFileTypes={[".csv", "text/csv"]}
        onSelect={(files) => {
          const file = files?.[0];
          if (file) void file.text().then(setText);
        }}
      >
        <Button className="self-start">{t("users.chooseCsv")}</Button>
      </FileTrigger>
      <Field
        label={t("users.csvText")}
        multiline
        value={text}
        onChange={setText}
        inputProps={{ spellCheck: false, placeholder: "roll_number,full_name,email" }}
        inputClassName="font-mono text-sm"
      />
      {parsed && (
        <div role="status" className="text-sm">
          <p>{t("users.readyCount", { count: parsed.rows.length })}</p>
          {parsed.problems.length > 0 && (
            <ul className="mt-1 list-disc ps-5 text-red-800">
              {parsed.problems.slice(0, 20).map((p) => (
                <li key={`${String(p.line)}-${p.problem}`}>
                  {t(`users.problem.${p.problem}`, { line: p.line })}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
      {mutation.isError && <ErrorNotice error={mutation.error} />}
      <Button
        variant="primary"
        className="self-start"
        isDisabled={!parsed || parsed.rows.length === 0 || parsed.problems.length > 0}
        isPending={mutation.isPending}
        onPress={() => {
          mutation.mutate();
        }}
      >
        {t("users.importButton", { count: parsed?.rows.length ?? 0 })}
      </Button>
    </Card>
  );
}

const STAFF_ROLES: RoleCode[] = ["admin", "author", "reviewer"];

function AddStaff({ onClose }: { onClose: () => void }) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [roles, setRoles] = useState<RoleCode[]>(["author"]);
  const mutation = useMutation({
    mutationFn: (body: { full_name: string; email: string; password: string; roles: RoleCode[] }) =>
      apiFetch<User>(`${IDENTITY_API}/users`, { method: "POST", body }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["users"] });
      onClose();
    },
  });
  return (
    <Modal
      isOpen
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      title={t("users.addStaff")}
    >
      <Form
        className="flex flex-col gap-3"
        onSubmit={(e) => {
          e.preventDefault();
          const data = new FormData(e.currentTarget);
          mutation.mutate({
            full_name: formText(data, "full_name"),
            email: formText(data, "email"),
            password: formText(data, "password"),
            roles,
          });
        }}
      >
        <Field name="full_name" label={t("users.fullName")} isRequired />
        <Field name="email" type="email" label={t("users.email")} isRequired />
        <Field
          name="password"
          type="password"
          label={t("users.initialPassword")}
          description={t("users.passwordHelp")}
          isRequired
          minLength={12}
        />
        <fieldset className="flex flex-wrap gap-4">
          <legend className="mb-1 text-sm font-medium text-slate-700">{t("users.roles")}</legend>
          {STAFF_ROLES.map((role) => (
            <Checkbox
              key={role}
              isSelected={roles.includes(role)}
              onChange={(on) => {
                setRoles((r) => (on ? [...r, role] : r.filter((x) => x !== role)));
              }}
            >
              {t(`roles.${role}`)}
            </Checkbox>
          ))}
        </fieldset>
        {mutation.isError && <ErrorNotice error={mutation.error} />}
        <div className="flex justify-end gap-2">
          <Button onPress={onClose}>{t("cancel")}</Button>
          <Button
            type="submit"
            variant="primary"
            isDisabled={roles.length === 0}
            isPending={mutation.isPending}
          >
            {t("users.create")}
          </Button>
        </div>
      </Form>
    </Modal>
  );
}

export function UsersPage() {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [role, setRole] = useState<RoleCode | "">("candidate");
  const [sheet, setSheet] = useState<ImportedCandidate[] | null>(null);
  const [adding, setAdding] = useState(false);
  const users = useUsers(role || undefined);

  if (sheet) {
    return (
      <CredentialSheet
        created={sheet}
        onClose={() => {
          setSheet(null);
        }}
      />
    );
  }
  return (
    <>
      <PageHeader
        title={t("users.title")}
        actions={
          <Button
            onPress={() => {
              setAdding(true);
            }}
          >
            {t("users.addStaff")}
          </Button>
        }
      />
      <div className="flex flex-col gap-4">
        <ImportCandidates
          onImported={(created) => {
            void queryClient.invalidateQueries({ queryKey: ["users"] });
            setSheet(created);
          }}
        />
        <Card className="flex flex-col gap-3">
          <label className="flex max-w-xs flex-col gap-1 text-sm font-medium text-slate-700">
            {t("users.show")}
            <select
              className={inputClass}
              value={role}
              onChange={(e) => {
                setRole(e.target.value as RoleCode | "");
              }}
            >
              <option value="candidate">{t("roles.candidate")}</option>
              {STAFF_ROLES.map((r) => (
                <option key={r} value={r}>
                  {t(`roles.${r}`)}
                </option>
              ))}
              <option value="">{t("users.everyone")}</option>
            </select>
          </label>
          {users.isPending && <Loading />}
          {users.isError && <ErrorNotice error={users.error} />}
          {users.data && (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <caption className="sr-only">{t("users.title")}</caption>
                <thead>
                  <tr className="border-b">
                    <th className="py-1 text-start">{t("users.fullName")}</th>
                    <th className="text-start">{t("users.login")}</th>
                    <th className="text-start">{t("users.roles")}</th>
                    <th className="text-start">{t("users.status")}</th>
                  </tr>
                </thead>
                <tbody>
                  {users.data.map((u) => (
                    <tr key={u.id} className="border-b border-slate-100">
                      <td className="py-1">{u.full_name}</td>
                      <td className="font-mono">{u.roll_number ?? u.email}</td>
                      <td>{u.roles.map((r) => t(`roles.${r}`)).join(", ")}</td>
                      <td>
                        <Badge tone={u.status === "active" ? "green" : "slate"}>
                          {t(`users.statuses.${u.status}`)}
                        </Badge>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <p className="mt-2 text-xs text-slate-600">
                {t("users.count", { count: users.data.length })}
              </p>
            </div>
          )}
        </Card>
      </div>
      {adding && (
        <AddStaff
          onClose={() => {
            setAdding(false);
          }}
        />
      )}
    </>
  );
}
