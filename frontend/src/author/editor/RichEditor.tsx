import { EditorContent, useEditor, useEditorState, type Editor } from "@tiptap/react";
import { useLayoutEffect, useMemo, useRef, useState } from "react";
import { FileTrigger, ToggleButton, Toolbar } from "react-aria-components";
import { useTranslation } from "react-i18next";

import { apiFetch, CONTENT_API } from "../../shared/api";
import { MathView } from "../../shared/richtext/MathView";
import type { PMNode } from "../../shared/types";
import { Button, Checkbox, ErrorNotice, Field, Modal } from "../../shared/ui";
import { questionExtensions, type MathEditRequest } from "./extensions";

const toolClass =
  "min-w-8 rounded px-2 py-1 text-sm outline-none data-[hovered]:bg-slate-100 data-[selected]:bg-blue-100 data-[selected]:text-blue-900 data-[focus-visible]:ring-2 data-[focus-visible]:ring-blue-500";

interface MathDraft {
  pos: number | null; // null when inserting
  latex: string;
  display: boolean;
}

function MarkButton({
  editor,
  mark,
  label,
  children,
}: {
  editor: Editor;
  mark: "bold" | "italic" | "underline" | "subscript" | "superscript";
  label: string;
  children: React.ReactNode;
}) {
  const active = useEditorState({ editor, selector: ({ editor: e }) => e.isActive(mark) });
  return (
    <ToggleButton
      aria-label={label}
      isSelected={active}
      className={toolClass}
      onChange={() => {
        editor.chain().focus().toggleMark(mark).run();
      }}
    >
      {children}
    </ToggleButton>
  );
}

function MathDialog({
  draft,
  onClose,
  onSave,
}: {
  draft: MathDraft;
  onClose: () => void;
  onSave: (draft: MathDraft) => void;
}) {
  const { t } = useTranslation();
  const [latex, setLatex] = useState(draft.latex);
  const [display, setDisplay] = useState(draft.display);
  return (
    <Modal
      isOpen
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      title={t("editor.formula")}
    >
      <Field
        label={t("editor.latex")}
        description={t("editor.latexHelp")}
        multiline
        value={latex}
        onChange={setLatex}
        autoFocus
        inputProps={{ spellCheck: false, dir: "ltr" }}
        inputClassName="font-mono"
      />
      {draft.pos === null && (
        <Checkbox isSelected={display} onChange={setDisplay}>
          {t("editor.displayFormula")}
        </Checkbox>
      )}
      <div
        aria-live="polite"
        className="min-h-12 rounded-md border border-dashed border-slate-300 p-3"
      >
        {latex.trim() ? <MathView latex={latex} display={display} /> : t("editor.previewEmpty")}
      </div>
      <div className="flex justify-end gap-2">
        <Button onPress={onClose}>{t("cancel")}</Button>
        <Button
          variant="primary"
          isDisabled={!latex.trim()}
          onPress={() => {
            onSave({ pos: draft.pos, latex: latex.trim(), display });
          }}
        >
          {draft.pos === null ? t("editor.insert") : t("editor.update")}
        </Button>
      </div>
    </Modal>
  );
}

function ImageDialog({
  onClose,
  onInsert,
}: {
  onClose: () => void;
  onInsert: (mediaId: string, alt: string) => void;
}) {
  const { t } = useTranslation();
  const [file, setFile] = useState<File | null>(null);
  const [alt, setAlt] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  return (
    <Modal
      isOpen
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      title={t("editor.image")}
    >
      <FileTrigger
        acceptedFileTypes={["image/png", "image/jpeg", "image/gif", "image/webp"]}
        onSelect={(files) => {
          setFile(files?.[0] ?? null);
        }}
      >
        <Button>{file ? file.name : t("editor.chooseImage")}</Button>
      </FileTrigger>
      <p className="text-xs text-slate-600">{t("editor.imageHelp")}</p>
      <Field
        label={t("editor.altText")}
        description={t("editor.altHelp")}
        value={alt}
        onChange={setAlt}
      />
      {error !== null && <ErrorNotice error={error} />}
      <div className="flex justify-end gap-2">
        <Button onPress={onClose}>{t("cancel")}</Button>
        <Button
          variant="primary"
          isDisabled={!file}
          isPending={busy}
          onPress={() => {
            if (!file) return;
            setBusy(true);
            setError(null);
            apiFetch<{ id: string }>(`${CONTENT_API}/media`, { method: "POST", body: file })
              .then((media) => {
                onInsert(media.id, alt.trim());
              })
              .catch((e: unknown) => {
                setError(e);
              })
              .finally(() => {
                setBusy(false);
              });
          }}
        >
          {t("editor.insert")}
        </Button>
      </div>
    </Modal>
  );
}

/** Rich-text editor for question and option content. Emits ProseMirror JSON. */
export function RichEditor({
  label,
  initial,
  onChange,
  compact = false,
  lang,
}: {
  label: string;
  initial: PMNode;
  onChange: (doc: PMNode) => void;
  compact?: boolean;
  lang?: string;
}) {
  const { t } = useTranslation();
  const [mathDraft, setMathDraft] = useState<MathDraft | null>(null);
  const [imageOpen, setImageOpen] = useState(false);
  const onChangeRef = useRef(onChange);
  useLayoutEffect(() => {
    onChangeRef.current = onChange;
  });

  const extensions = useMemo(
    () =>
      questionExtensions((request: MathEditRequest) => {
        setMathDraft({ pos: request.pos, latex: request.latex, display: request.display });
      }),
    [],
  );
  const editor = useEditor({
    extensions,
    content: initial,
    editorProps: {
      attributes: {
        "aria-label": label,
        "aria-multiline": "true",
        role: "textbox",
        ...(lang ? { lang } : {}),
        class: `ProseMirror-oas rounded-b-md border border-t-0 border-slate-300 bg-white px-3 py-2 outline-none focus:ring-2 focus:ring-blue-200 ${compact ? "min-h-12" : "min-h-32"}`,
      },
    },
    onUpdate: ({ editor: e }) => {
      onChangeRef.current(e.getJSON() as unknown as PMNode);
    },
  });

  const lists = useEditorState({
    editor,
    selector: ({ editor: e }) => ({
      bullet: e.isActive("bulletList"),
      ordered: e.isActive("orderedList"),
    }),
  });

  return (
    <div>
      <Toolbar
        aria-label={t("editor.toolbar", { field: label })}
        className="flex flex-wrap gap-0.5 rounded-t-md border border-slate-300 bg-slate-50 p-1"
      >
        <MarkButton editor={editor} mark="bold" label={t("editor.bold")}>
          <b>B</b>
        </MarkButton>
        <MarkButton editor={editor} mark="italic" label={t("editor.italic")}>
          <i>I</i>
        </MarkButton>
        <MarkButton editor={editor} mark="underline" label={t("editor.underline")}>
          <u>U</u>
        </MarkButton>
        <MarkButton editor={editor} mark="subscript" label={t("editor.subscript")}>
          x<sub>2</sub>
        </MarkButton>
        <MarkButton editor={editor} mark="superscript" label={t("editor.superscript")}>
          x<sup>2</sup>
        </MarkButton>
        {!compact && (
          <>
            <ToggleButton
              aria-label={t("editor.bulletList")}
              isSelected={lists.bullet}
              className={toolClass}
              onChange={() => {
                editor.chain().focus().toggleBulletList().run();
              }}
            >
              •
            </ToggleButton>
            <ToggleButton
              aria-label={t("editor.orderedList")}
              isSelected={lists.ordered}
              className={toolClass}
              onChange={() => {
                editor.chain().focus().toggleOrderedList().run();
              }}
            >
              1.
            </ToggleButton>
          </>
        )}
        <Button
          size="sm"
          variant="ghost"
          aria-label={t("editor.insertFormula")}
          onPress={() => {
            setMathDraft({ pos: null, latex: "", display: false });
          }}
        >
          ∑ {t("editor.formulaShort")}
        </Button>
        <Button
          size="sm"
          variant="ghost"
          aria-label={t("editor.insertImage")}
          onPress={() => {
            setImageOpen(true);
          }}
        >
          🖼 {t("editor.imageShort")}
        </Button>
      </Toolbar>
      <EditorContent editor={editor} />
      {mathDraft && (
        <MathDialog
          draft={mathDraft}
          onClose={() => {
            setMathDraft(null);
          }}
          onSave={(d) => {
            const chain = editor.chain().focus();
            if (d.pos === null) {
              chain
                .insertContent({
                  type: d.display ? "mathBlock" : "mathInline",
                  attrs: { latex: d.latex },
                })
                .run();
            } else {
              const pos = d.pos;
              chain
                .command(({ tr }) => {
                  tr.setNodeAttribute(pos, "latex", d.latex);
                  return true;
                })
                .run();
            }
            setMathDraft(null);
          }}
        />
      )}
      {imageOpen && (
        <ImageDialog
          onClose={() => {
            setImageOpen(false);
          }}
          onInsert={(mediaId, alt) => {
            editor.chain().focus().insertContent({ type: "image", attrs: { mediaId, alt } }).run();
            setImageOpen(false);
          }}
        />
      )}
    </div>
  );
}
